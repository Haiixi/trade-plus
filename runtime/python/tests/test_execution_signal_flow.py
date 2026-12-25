"""Unit tests for execution_engine signal → order helpers."""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from tradepulse_runtime.execution_engine import db, risk_api, signal_flow
from tradepulse_runtime.execution_engine.db import RiskStatesUnavailable
from tradepulse_runtime.execution_engine.risk_api import RiskApiUnavailable
from tradepulse_runtime.execution_engine.signal_flow import (
    BOOK_ORDER_QTY,
    client_order_id,
    drain_book_signals,
    drain_signals,
    handle_book_signal,
    handle_signal,
    iso_z,
    make_client_order_id,
    parse_execution_json,
    parse_qty,
)

_SIGNAL_FLOW_LOG = "tradepulse_runtime.execution_engine.signal_flow"


@pytest.fixture(autouse=True)
def legacy_signal_route(monkeypatch):
    """
    Pin TRADEPULSE_SIGNAL_EXECUTION_ROUTE=legacy for every test here.

    The legacy signal ordering path (handle_signal / handle_book_signal /
    drain_signals) is gated by TRADEPULSE_SIGNAL_EXECUTION_ROUTE; the default
    "plan" route returns before touching the DB because ordering now lives in
    the backend plan chain (需求 §15.3 / D7). This module verifies the legacy
    ordering behavior itself, so the route is pinned to "legacy".
    """
    monkeypatch.setenv("TRADEPULSE_SIGNAL_EXECUTION_ROUTE", "legacy")


@pytest.fixture(autouse=True)
def mock_risk():
    """
    Default risk-evaluation environment for every test in this module.

    Patches ``signal_flow.risk_api`` with a client that answers
    ``allowed=true`` (tests needing a block override ``evaluate_order``), and
    clears the module-level throttle/log caches around each test so verdicts
    never leak between cases.
    """
    signal_flow._RISK_SKIP_CACHE.clear()
    signal_flow._RISK_ERROR_LOGGED.clear()
    signal_flow._RISK_BLOCK_LOGGED.clear()
    with patch("tradepulse_runtime.execution_engine.signal_flow.risk_api") as mock:
        mock.RiskApiUnavailable = RiskApiUnavailable
        mock.base_url.return_value = risk_api.DEFAULT_BASE_URL
        mock.evaluate_order.return_value = {"allowed": True, "checks": []}
        yield mock
    signal_flow._RISK_SKIP_CACHE.clear()
    signal_flow._RISK_ERROR_LOGGED.clear()
    signal_flow._RISK_BLOCK_LOGGED.clear()


def test_iso_z_utc_seconds():
    dt = datetime(2026, 8, 10, 12, 0, 0, 123456, tzinfo=timezone.utc)
    assert iso_z(dt) == "2026-08-10T12:00:00Z"


def test_iso_z_naive_assumed_utc():
    dt = datetime(2026, 8, 10, 12, 0, 0)
    assert iso_z(dt) == "2026-08-10T12:00:00Z"


def test_client_order_id_stable():
    pub = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    bar_time = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    assert client_order_id(pub, bar_time) == f"sig:{pub}:{iso_z(bar_time)}"
    assert make_client_order_id(str(pub), bar_time) == (
        "sig:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee:2026-08-10T12:00:00Z"
    )
    # VARCHAR(64) budget: sig: + uuid(36) + : + iso(20) = 61
    assert len(client_order_id(pub, bar_time)) <= 64


def test_parse_execution_json_dict_and_string():
    assert parse_execution_json({"mode": "PAPER", "qty": "1"})["mode"] == "PAPER"
    assert parse_execution_json('{"mode":"OFF"}') == {"mode": "OFF"}
    assert parse_execution_json(None) == {}
    assert parse_execution_json("not-json") == {}
    assert parse_execution_json([]) == {}


def test_parse_qty():
    assert parse_qty("100") == Decimal("100")
    assert parse_qty("0.5") == Decimal("0.5")
    assert parse_qty("0") is None
    assert parse_qty("-1") is None
    assert parse_qty("abc") is None
    assert parse_qty(None) is None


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


def test_handle_signal_skips_mode_off():
    conn = MagicMock()
    strategy = {
        "id": 10,
        "public_id": UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
        "user_id": 1,
        "asset_class": "CRYPTO",
        "status": "ACTIVE",
        "execution_json": {"mode": "OFF"},
    }
    with patch(
        "tradepulse_runtime.execution_engine.signal_flow.db"
    ) as mock_db:
        mock_db.load_strategy.return_value = strategy
        handle_signal(conn, _signal())
        mock_db.insert_signal_order.assert_not_called()


def test_handle_signal_skips_inactive_strategy():
    conn = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.signal_flow.db"
    ) as mock_db:
        mock_db.load_strategy.return_value = {
            "id": 10,
            "public_id": UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
            "user_id": 1,
            "asset_class": "CRYPTO",
            "status": "PAUSED",
            "execution_json": {
                "mode": "PAPER",
                "accountPublicId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                "qty": "1",
            },
        }
        handle_signal(conn, _signal())
        mock_db.insert_signal_order.assert_not_called()


def test_handle_signal_uses_subscription_execution_and_coid():
    conn = MagicMock()
    sub_pub = UUID("cccccccc-cccc-cccc-dddd-eeeeeeeeeeee")
    acct = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    bar = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        mock_db.load_strategy.return_value = {
            "id": 10,
            "public_id": UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
            "user_id": 7,
            "asset_class": "CRYPTO",
            "status": "ACTIVE",
            "execution_json": {"mode": "OFF"},
        }
        mock_db.load_subscription.return_value = {
            "id": 3,
            "public_id": sub_pub,
            "user_id": 7,
            "status": "ACTIVE",
            "execution_json": {
                "mode": "PAPER",
                "accountPublicId": str(acct),
                "qty": "0.5",
            },
        }
        mock_db.load_account_by_public_id.return_value = {
            "id": 99,
            "public_id": acct,
            "user_id": 7,
            "mode": "PAPER",
            "asset_class": "CRYPTO",
        }
        mock_db.load_candle_close.return_value = Decimal("42000")
        mock_db.load_risk_block.return_value = None
        mock_db.insert_signal_order.return_value = True

        handle_signal(conn, _signal(bar_time=bar, subscription_id=3))

        mock_db.load_subscription.assert_called_once_with(conn, 3)
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["client_order_id"] == client_order_id(sub_pub, bar)
        assert kwargs["quantity"] == Decimal("0.5")


def test_handle_signal_inserts_paper_order():
    conn = MagicMock()
    pub = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    acct = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    bar = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    with patch(
        "tradepulse_runtime.execution_engine.signal_flow.db"
    ) as mock_db:
        mock_db.load_strategy.return_value = {
            "id": 10,
            "public_id": pub,
            "user_id": 7,
            "asset_class": "CRYPTO",
            "status": "ACTIVE",
            "execution_json": {
                "mode": "PAPER",
                "accountPublicId": str(acct),
                "qty": "0.5",
            },
        }
        mock_db.load_account_by_public_id.return_value = {
            "id": 99,
            "public_id": acct,
            "user_id": 7,
            "mode": "PAPER",
            "asset_class": "CRYPTO",
        }
        mock_db.load_candle_close.return_value = Decimal("42000")
        mock_db.load_risk_block.return_value = None
        mock_db.insert_signal_order.return_value = True

        handle_signal(conn, _signal(bar_time=bar))

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["account_id"] == 99
        assert kwargs["side"] == "BUY"
        assert kwargs["quantity"] == Decimal("0.5")
        assert kwargs["price"] == Decimal("42000")
        assert kwargs["strategy_id"] == 10
        assert kwargs["client_order_id"] == client_order_id(pub, bar)
        assert kwargs["mode"] == "PAPER"
        assert kwargs["connection_id"] is None


def test_handle_signal_skips_live_when_gated(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    conn = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.signal_flow.db"
    ) as mock_db:
        mock_db.load_strategy.return_value = {
            "id": 10,
            "public_id": UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
            "user_id": 1,
            "asset_class": "CRYPTO",
            "status": "ACTIVE",
            "execution_json": {
                "mode": "LIVE",
                "accountPublicId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                "qty": "1",
                "connectionPublicId": "cccccccc-cccc-cccc-cccc-cccccccccccc",
            },
        }
        handle_signal(conn, _signal())
        mock_db.insert_signal_order.assert_not_called()


def test_handle_signal_inserts_live_order(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()
    pub = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    acct = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    conn_pub = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
    bar = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    with patch(
        "tradepulse_runtime.execution_engine.signal_flow.db"
    ) as mock_db:
        mock_db.load_strategy.return_value = {
            "id": 10,
            "public_id": pub,
            "user_id": 7,
            "asset_class": "CRYPTO",
            "status": "ACTIVE",
            "execution_json": {
                "mode": "LIVE",
                "accountPublicId": str(acct),
                "qty": "0.001",
                "connectionPublicId": str(conn_pub),
            },
        }
        mock_db.load_account_by_public_id.return_value = {
            "id": 99,
            "public_id": acct,
            "user_id": 7,
            "mode": "PAPER",
            "asset_class": "CRYPTO",
        }
        mock_db.load_connection_by_public_id.return_value = {
            "id": 55,
            "public_id": conn_pub,
            "user_id": 7,
            "venue": "BINANCE",
            "network": "TESTNET",
            "status": "ACTIVE",
        }
        mock_db.load_candle_close.return_value = Decimal("42000")
        mock_db.load_risk_block.return_value = None
        mock_db.insert_signal_order.return_value = True

        handle_signal(conn, _signal(bar_time=bar))

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["mode"] == "LIVE"
        assert kwargs["connection_id"] == 55
        assert kwargs["quantity"] == Decimal("0.001")
        assert kwargs["client_order_id"] == client_order_id(pub, bar)


def _tripped_risk_state(**overrides):
    state = {"kill_triggered_at": None, "cooldown_until": None}
    state.update(overrides)
    return state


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
    mock_db.load_book.return_value = _enabled_book()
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


def _live_signal_env(mock_db):
    """PAPER env upgraded to a LIVE strategy with an ACTIVE connection."""
    _paper_signal_env(mock_db)
    mock_db.load_strategy.return_value = {
        **mock_db.load_strategy.return_value,
        "execution_json": {
            "mode": "LIVE",
            "accountPublicId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "qty": "0.5",
            "connectionPublicId": "cccccccc-cccc-cccc-cccc-cccccccccccc",
        },
    }
    mock_db.load_connection_by_public_id.return_value = {
        "id": 55,
        "public_id": UUID("cccccccc-cccc-cccc-cccc-cccccccccccc"),
        "user_id": 7,
        "status": "ACTIVE",
    }


def _blocked_verdict(**overrides):
    """A 200 verdict refusing the order, shaped like the Java contract."""
    verdict = {
        "allowed": False,
        "reducing": False,
        "riskTier": "LOW",
        "checks": [
            {
                "code": "ORDERS_PER_DAY",
                "pass": False,
                "blocking": True,
                "detail": "daily cap reached",
            }
        ],
        "suggestions": [],
    }
    verdict.update(overrides)
    return verdict


def _not_configured_error():
    err = RiskApiUnavailable("not configured: TRADEPULSE_INTERNAL_TOKEN is empty")
    err.not_configured = True
    return err


def test_handle_signal_skips_when_kill_switch_active():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            kill_triggered_at=datetime(2026, 8, 10, 11, 0, 0, tzinfo=timezone.utc)
        )

        handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_not_called()


def test_handle_signal_skips_when_in_cooldown():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            cooldown_until=datetime(2026, 8, 10, 13, 0, 0, tzinfo=timezone.utc)
        )

        handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_not_called()


def test_handle_signal_inserts_when_no_risk_state_row():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)

        handle_signal(conn, _signal())

        mock_db.load_risk_block.assert_called_once_with(conn, 99)
        mock_db.insert_signal_order.assert_called_once()


def test_handle_signal_inserts_after_kill_reset():
    # A reset row (kill_triggered_at and cooldown_until both NULL) matches
    # neither guard in SQL, so load_risk_block returns None like an absent row.
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)

        handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_called_once()


def test_risk_block_reason_ignores_reset_state():
    # Defensive: even a returned row with both timestamps NULL must not block.
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        mock_db.load_risk_block.return_value = _tripped_risk_state()
        assert signal_flow._risk_block_reason(conn, 99) is None


def test_handle_signal_inserts_when_risk_table_missing(monkeypatch, caplog):
    monkeypatch.setattr(signal_flow, "_RISK_TABLE_WARNED", False)
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.load_risk_block.side_effect = RiskStatesUnavailable(
            "risk_states table missing"
        )
        with caplog.at_level(
            logging.WARNING, logger="tradepulse_runtime.execution_engine.signal_flow"
        ):
            handle_signal(conn, _signal())
            handle_signal(conn, _signal())

        assert mock_db.insert_signal_order.call_count == 2
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1


def test_handle_signal_table_missing_does_not_rollback_prior_orders(monkeypatch, caplog):
    # A missing risk_states table must not disturb the caller's transaction:
    # it is treated as "not tripped", so every signal in the batch still
    # inserts its order and no rollback touches the prior writes.
    monkeypatch.setattr(signal_flow, "_RISK_TABLE_WARNED", False)
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.load_risk_block.side_effect = [
            None,
            RiskStatesUnavailable("risk_states table missing"),
            None,
        ]
        with caplog.at_level(
            logging.WARNING, logger="tradepulse_runtime.execution_engine.signal_flow"
        ):
            handle_signal(conn, _signal(id=1))
            handle_signal(conn, _signal(id=2))
            handle_signal(conn, _signal(id=3))

        conn.rollback.assert_not_called()
        assert mock_db.insert_signal_order.call_count == 3
        # The middle signal took the missing-table path: one-time warning only.
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1


def test_drain_signals_inserts_all_orders_when_risk_table_missing():
    # One drain batch = one transaction: both signals in the batch must still
    # produce orders when the table is missing, with no rollback in between.
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.load_risk_block.side_effect = RiskStatesUnavailable(
            "risk_states table missing"
        )
        mock_db.list_recent_unprocessed_signals.return_value = [
            _signal(id=1),
            _signal(id=2),
        ]

        assert drain_signals(conn) == 2

        conn.rollback.assert_not_called()
        assert mock_db.insert_signal_order.call_count == 2


def test_load_risk_block_missing_table_does_not_rollback(monkeypatch):
    # db level: the to_regclass probe never fails, so no rollback is issued
    # and no query against risk_states is executed at all.
    monkeypatch.setattr(db, "_RISK_TABLE_OK", False)
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = {"reg": None}

    with pytest.raises(db.RiskStatesUnavailable):
        db.load_risk_block(conn, 99)

    conn.rollback.assert_not_called()
    executed = [c.args[0] for c in cur.execute.call_args_list]
    assert len(executed) == 1
    assert "to_regclass" in executed[0]


def test_load_risk_block_queries_state_when_table_exists(monkeypatch):
    monkeypatch.setattr(db, "_RISK_TABLE_OK", True)
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    killed_at = datetime(2026, 8, 10, 11, 0, 0, tzinfo=timezone.utc)
    cur.fetchone.return_value = {"kill_triggered_at": killed_at, "cooldown_until": None}

    state = db.load_risk_block(conn, 99)

    assert state == {"kill_triggered_at": killed_at, "cooldown_until": None}
    executed = [c.args[0] for c in cur.execute.call_args_list]
    assert any("FROM risk_states" in sql for sql in executed)
    conn.rollback.assert_not_called()


def test_load_risk_block_reprobes_once_table_appears(monkeypatch):
    # A missing table must NOT be cached: after the V31 migration runs, the
    # same process re-probes on the next call and checks risk state again.
    monkeypatch.setattr(db, "_RISK_TABLE_OK", False)
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    killed_at = datetime(2026, 8, 10, 11, 0, 0, tzinfo=timezone.utc)

    # First call: probe sees no table (NULL row) → unavailable, not cached.
    # Second call: probe sees the table, then the real query returns a row.
    cur.fetchone.side_effect = [
        {"reg": None},
        {"reg": 12345},
        {"kill_triggered_at": killed_at, "cooldown_until": None},
    ]
    with pytest.raises(db.RiskStatesUnavailable):
        db.load_risk_block(conn, 99)
    assert db._RISK_TABLE_OK is False

    state = db.load_risk_block(conn, 99)
    assert state == {"kill_triggered_at": killed_at, "cooldown_until": None}
    assert db._RISK_TABLE_OK is True

    executed = [c.args[0] for c in cur.execute.call_args_list]
    assert "to_regclass" in executed[0]
    assert "to_regclass" in executed[1]
    assert any("FROM risk_states" in sql for sql in executed)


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


def _enabled_book(**overrides):
    book = {
        "id": 20,
        "public_id": UUID("dddddddd-dddd-dddd-dddd-dddddddddddd"),
        "user_id": 7,
        "asset_class": "CRYPTO",
        "execution_enabled": True,
        "account_id": 99,
        "execution_mode": "PAPER",
        "connection_id": None,
    }
    book.update(overrides)
    return book


def test_handle_book_signal_inserts_paper_order():
    conn = MagicMock()
    book_pub = UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
    bar = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        mock_db.load_book.return_value = _enabled_book(public_id=book_pub)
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

        handle_book_signal(conn, _book_signal(bar_time=bar))

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["account_id"] == 99
        assert kwargs["side"] == "BUY"
        assert kwargs["quantity"] == BOOK_ORDER_QTY
        assert kwargs["price"] == Decimal("42000")
        assert kwargs["strategy_id"] is None
        assert kwargs["book_id"] == 20
        assert kwargs["client_order_id"] == client_order_id(book_pub, bar)
        assert kwargs["mode"] == "PAPER"
        assert kwargs["connection_id"] is None


def test_handle_book_signal_skips_when_disabled():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        mock_db.load_book.return_value = _enabled_book(execution_enabled=False)
        handle_book_signal(conn, _book_signal())
        mock_db.insert_signal_order.assert_not_called()


def test_handle_book_signal_skips_when_kill_switch_active():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            kill_triggered_at=datetime(2026, 8, 10, 11, 0, 0, tzinfo=timezone.utc)
        )

        handle_book_signal(conn, _book_signal())

        mock_db.insert_signal_order.assert_not_called()


def test_handle_book_signal_skips_when_in_cooldown():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            cooldown_until=datetime(2026, 8, 10, 13, 0, 0, tzinfo=timezone.utc)
        )

        handle_book_signal(conn, _book_signal())

        mock_db.insert_signal_order.assert_not_called()


def test_handle_book_signal_inserts_when_no_risk_state_row():
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)

        handle_book_signal(conn, _book_signal())

        mock_db.load_risk_block.assert_called_once_with(conn, 99)
        mock_db.insert_signal_order.assert_called_once()


def test_handle_book_signal_inserts_when_risk_table_missing(monkeypatch):
    monkeypatch.setattr(signal_flow, "_RISK_TABLE_WARNED", False)
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)
        mock_db.load_risk_block.side_effect = RiskStatesUnavailable(
            "risk_states table missing"
        )

        handle_book_signal(conn, _book_signal())

        mock_db.insert_signal_order.assert_called_once()


def test_drain_book_signals_handles_pending():
    conn = MagicMock()
    pending = [_book_signal()]
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        mock_db.list_recent_unprocessed_book_signals.return_value = pending
        with patch(
            "tradepulse_runtime.execution_engine.signal_flow.handle_book_signal"
        ) as mock_handle:
            assert drain_book_signals(conn) == 1
            mock_handle.assert_called_once_with(conn, pending[0])


# ---------------------------------------------------------------------------
# Risk-limit evaluation gate (evaluated after price fetch, before insert)


def test_handle_signal_calls_risk_evaluate_with_contract_params(mock_risk):
    # The gate passes the raw Decimals through; qty/price decimal-STRING
    # formatting is risk_api.decimal_str's job and is pinned in
    # test_execution_risk_api.py against the MockTransport-captured body.
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)

        handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_called_once()
        mock_risk.evaluate_order.assert_called_once()
        kwargs = mock_risk.evaluate_order.call_args.kwargs
        assert isinstance(kwargs["account_id"], int)
        assert kwargs["account_id"] == 99
        assert kwargs["instrument_id"] == "BTCUSDT"
        assert kwargs["side"] == "BUY"
        assert kwargs["qty"] == Decimal("0.5")
        assert kwargs["price"] == Decimal("42000")
        assert kwargs["source"] == "SIGNAL"
        # Context fields for the backend's alert dedup / snapshot rendering.
        assert kwargs["client_order_id"] == client_order_id(
            UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
            datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc),
        )
        assert kwargs["strategy_id"] == 10
        assert kwargs["mode"] == "PAPER"
        assert kwargs["interval"] == "1h"


def test_handle_signal_evaluate_side_is_uppercased(mock_risk):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)

        handle_signal(conn, _signal(side="sell"))

        assert mock_risk.evaluate_order.call_args.kwargs["side"] == "SELL"


def test_handle_signal_blocked_by_limits_skips_order_and_logs_check_codes(
    mock_risk, caplog
):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = _blocked_verdict(
            checks=[
                {"code": "ORDERS_PER_DAY", "pass": False, "blocking": True,
                 "detail": "daily cap reached"},
                {"code": "MAX_NOTIONAL", "pass": False, "blocking": True,
                 "detail": "notional 947.6 over 500"},
            ]
        )

        with caplog.at_level(logging.WARNING, logger=_SIGNAL_FLOW_LOG):
            handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_not_called()
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        message = warnings[0].getMessage()
        assert "ORDERS_PER_DAY" in message
        assert "daily cap reached" in message
        assert "MAX_NOTIONAL" in message


def test_handle_signal_blocked_when_evaluation_unavailable(mock_risk, caplog):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.side_effect = RiskApiUnavailable(
            "evaluate rejected: HTTP 401"
        )

        with caplog.at_level(logging.ERROR, logger=_SIGNAL_FLOW_LOG):
            handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_not_called()
        assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_handle_signal_risk_422_refusal_blocks_with_warning_not_error(
    mock_risk, caplog
):
    # Java answers 422 RISK_LIMIT_BREACH for a definitive refusal (risk_api
    # normalizes it into this allowed=false verdict): the gate must treat it
    # as a normal limit block (one warning per window with the reason), not
    # as an evaluation failure.
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = {
            "allowed": False,
            "checks": [
                {
                    "code": "RISK_LIMIT_BREACH",
                    "pass": False,
                    "blocking": True,
                    "detail": "account equity not positive",
                }
            ],
            "suggestions": [],
        }

        with caplog.at_level(logging.DEBUG, logger=_SIGNAL_FLOW_LOG):
            handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_not_called()
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        message = warnings[0].getMessage()
        assert "RISK_LIMIT_BREACH" in message
        assert "account equity not positive" in message
        assert not any(r.levelno >= logging.ERROR for r in caplog.records)


@pytest.mark.parametrize(
    "side_effect",
    [
        RiskApiUnavailable("request failed: ConnectError"),
        RiskApiUnavailable("request failed: ReadTimeout"),
        RiskApiUnavailable("evaluate rejected: HTTP 404"),
        RiskApiUnavailable("evaluate rejected: HTTP 500"),
        RiskApiUnavailable("bad response: invalid JSON"),
        RuntimeError("boom"),  # any unexpected gate error must fail closed too
    ],
    ids=["connect", "timeout", "404", "500", "bad-json", "unexpected"],
)
def test_handle_signal_fails_closed_without_raising(mock_risk, side_effect, caplog):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.side_effect = side_effect

        with caplog.at_level(logging.DEBUG, logger=_SIGNAL_FLOW_LOG):
            handle_signal(conn, _signal())  # must not raise

        mock_db.insert_signal_order.assert_not_called()
        conn.rollback.assert_not_called()
        assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_handle_signal_without_token_fails_closed_logs_env_names(
    monkeypatch, caplog
):
    monkeypatch.delenv("TRADEPULSE_INTERNAL_TOKEN", raising=False)
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", "http://risk.internal:9090")
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        # Swap the fixture's mock back for the real client module.
        with patch(
            "tradepulse_runtime.execution_engine.signal_flow.risk_api", risk_api
        ):
            with patch.object(risk_api, "client") as mock_client_factory:
                with caplog.at_level(logging.DEBUG, logger=_SIGNAL_FLOW_LOG):
                    handle_signal(conn, _signal())
                    handle_signal(conn, _signal())

                # Fail-closed without ever touching the HTTP client.
                mock_client_factory.assert_not_called()
                mock_db.insert_signal_order.assert_not_called()

        errors = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert len(errors) == 1  # one global error per recheck window
        message = errors[0].getMessage()
        assert "TRADEPULSE_INTERNAL_TOKEN" in message
        assert "TRADEPULSE_RISK_API_BASE_URL" in message
        assert "paused" in message


def test_handle_signal_throttles_evaluation_within_window(
    mock_risk, monkeypatch, caplog
):
    clock = {"t": 1000.0}
    monkeypatch.setattr(signal_flow, "_now", lambda: clock["t"])
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = _blocked_verdict()

        with caplog.at_level(logging.DEBUG, logger=_SIGNAL_FLOW_LOG):
            handle_signal(conn, _signal())
            handle_signal(conn, _signal())  # same client_order_id → throttled

        assert mock_risk.evaluate_order.call_count == 1
        mock_db.insert_signal_order.assert_not_called()
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1  # second hit logs debug only


def test_handle_signal_reevaluates_after_recheck_window(
    mock_risk, monkeypatch, caplog
):
    clock = {"t": 1000.0}
    monkeypatch.setattr(signal_flow, "_now", lambda: clock["t"])
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = _blocked_verdict()

        with caplog.at_level(logging.DEBUG, logger=_SIGNAL_FLOW_LOG):
            handle_signal(conn, _signal())
            clock["t"] += 61  # TRADEPULSE_RISK_RECHECK_SEC default expired
            handle_signal(conn, _signal())

        assert mock_risk.evaluate_order.call_count == 2
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 2


def test_handle_signal_recovers_after_block_when_window_expires(
    mock_risk, monkeypatch
):
    # The signal is re-swept for a full hour; once the recheck window expires
    # and the verdict flips to allowed, the order must go through.
    clock = {"t": 1000.0}
    monkeypatch.setattr(signal_flow, "_now", lambda: clock["t"])
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_risk.evaluate_order.side_effect = [
            _blocked_verdict(),
            {"allowed": True, "checks": []},
        ]
        handle_signal(conn, _signal())  # blocked
        mock_db.insert_signal_order.assert_not_called()
        assert signal_flow._RISK_SKIP_CACHE  # block verdict cached

        clock["t"] += 61  # TRADEPULSE_RISK_RECHECK_SEC default expired
        handle_signal(conn, _signal())  # quota released → recover

        assert mock_db.insert_signal_order.call_count == 1
        assert not signal_flow._RISK_SKIP_CACHE  # stale entry cleared on allow


def test_handle_signal_kill_switch_preempts_risk_evaluation(mock_risk):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            kill_triggered_at=datetime(2026, 8, 10, 11, 0, 0, tzinfo=timezone.utc)
        )

        handle_signal(conn, _signal())

        mock_risk.evaluate_order.assert_not_called()
        mock_db.insert_signal_order.assert_not_called()


def test_handle_book_signal_kill_switch_preempts_risk_evaluation(mock_risk):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            cooldown_until=datetime(2026, 8, 10, 13, 0, 0, tzinfo=timezone.utc)
        )

        handle_book_signal(conn, _book_signal())

        mock_risk.evaluate_order.assert_not_called()
        mock_db.insert_signal_order.assert_not_called()


def test_handle_signal_risk_blocked_info_logged_once_per_window(
    mock_risk, monkeypatch, caplog
):
    # The signal is re-swept every poll (~2s) for a full hour, so the
    # kill-switch skip must log info once per recheck window per signal,
    # then debug. Log throttling ONLY: the risk-state DB check still runs on
    # every sweep (a RESET recovers on the next round), and no order is made.
    clock = {"t": 1000.0}
    monkeypatch.setattr(signal_flow, "_now", lambda: clock["t"])
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            kill_triggered_at=datetime(2026, 8, 10, 11, 0, 0, tzinfo=timezone.utc)
        )

        with caplog.at_level(logging.DEBUG, logger=_SIGNAL_FLOW_LOG):
            handle_signal(conn, _signal())
            handle_signal(conn, _signal())  # same signal, next ~2s sweep

            assert mock_db.load_risk_block.call_count == 2  # checked every sweep
            mock_db.insert_signal_order.assert_not_called()
            infos = [
                r
                for r in caplog.records
                if r.levelno == logging.INFO and "risk-blocked" in r.getMessage()
            ]
            assert len(infos) == 1

            clock["t"] += 61  # TRADEPULSE_RISK_RECHECK_SEC default expired
            handle_signal(conn, _signal())

        assert mock_db.load_risk_block.call_count == 3
        mock_db.insert_signal_order.assert_not_called()
        infos = [
            r
            for r in caplog.records
            if r.levelno == logging.INFO and "risk-blocked" in r.getMessage()
        ]
        assert len(infos) == 2


def test_handle_book_signal_risk_blocked_info_logged_once_per_window(
    mock_risk, monkeypatch, caplog
):
    clock = {"t": 1000.0}
    monkeypatch.setattr(signal_flow, "_now", lambda: clock["t"])
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)
        mock_db.load_risk_block.return_value = _tripped_risk_state(
            cooldown_until=datetime(2026, 8, 10, 13, 0, 0, tzinfo=timezone.utc)
        )

        with caplog.at_level(logging.DEBUG, logger=_SIGNAL_FLOW_LOG):
            handle_book_signal(conn, _book_signal())
            handle_book_signal(conn, _book_signal())  # same signal, next sweep

            assert mock_db.load_risk_block.call_count == 2  # checked every sweep
            mock_db.insert_signal_order.assert_not_called()
            infos = [
                r
                for r in caplog.records
                if r.levelno == logging.INFO and "risk-blocked" in r.getMessage()
            ]
            assert len(infos) == 1

            clock["t"] += 61  # TRADEPULSE_RISK_RECHECK_SEC default expired
            handle_book_signal(conn, _book_signal())

        assert mock_db.load_risk_block.call_count == 3
        mock_db.insert_signal_order.assert_not_called()
        infos = [
            r
            for r in caplog.records
            if r.levelno == logging.INFO and "risk-blocked" in r.getMessage()
        ]
        assert len(infos) == 2


def test_handle_signal_live_allowed_inserts_live_order(mock_risk, monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _live_signal_env(mock_db)

        handle_signal(conn, _signal())

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["mode"] == "LIVE"
        assert kwargs["connection_id"] == 55
        evaluate_kwargs = mock_risk.evaluate_order.call_args.kwargs
        assert evaluate_kwargs["account_id"] == 99
        assert evaluate_kwargs["qty"] == Decimal("0.5")


def test_handle_signal_live_blocked_by_limits_does_not_insert(
    mock_risk, monkeypatch
):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _live_signal_env(mock_db)
        mock_risk.evaluate_order.return_value = _blocked_verdict()

        handle_signal(conn, _signal())

        mock_risk.evaluate_order.assert_called_once()
        mock_db.insert_signal_order.assert_not_called()


def test_handle_book_signal_calls_risk_evaluate_with_qty_1(mock_risk):
    conn = MagicMock()
    book_pub = UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
    bar = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)

        handle_book_signal(conn, _book_signal())

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_risk.evaluate_order.call_args.kwargs
        assert kwargs["account_id"] == 99
        assert kwargs["qty"] == BOOK_ORDER_QTY
        assert kwargs["price"] == Decimal("42000")
        assert kwargs["side"] == "BUY"
        assert kwargs["source"] == "SIGNAL"
        # Book signals carry no strategy_id; the rest is context passthrough.
        assert kwargs["client_order_id"] == client_order_id(book_pub, bar)
        assert kwargs["strategy_id"] is None
        assert kwargs["mode"] == "PAPER"
        assert kwargs["interval"] == "1h"


def test_handle_book_signal_blocked_by_limits_does_not_insert(mock_risk, caplog):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)
        mock_risk.evaluate_order.return_value = _blocked_verdict()

        with caplog.at_level(logging.WARNING, logger=_SIGNAL_FLOW_LOG):
            handle_book_signal(conn, _book_signal())

        mock_db.insert_signal_order.assert_not_called()
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "ORDERS_PER_DAY" in warnings[0].getMessage()


def test_handle_book_signal_unavailable_fails_closed(mock_risk):
    conn = MagicMock()
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_book_env(mock_db)
        mock_risk.evaluate_order.side_effect = RiskApiUnavailable(
            "request failed: ReadTimeout"
        )

        handle_book_signal(conn, _book_signal())  # must not raise

        mock_db.insert_signal_order.assert_not_called()
        conn.rollback.assert_not_called()


def test_drain_signals_blocked_signal_does_not_rollback_batch(mock_risk):
    conn = MagicMock()
    bar1 = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    bar2 = datetime(2026, 8, 10, 13, 0, 0, tzinfo=timezone.utc)
    with patch("tradepulse_runtime.execution_engine.signal_flow.db") as mock_db:
        _paper_signal_env(mock_db)
        mock_db.list_recent_unprocessed_signals.return_value = [
            _signal(id=1, bar_time=bar1),
            _signal(id=2, bar_time=bar2),
        ]
        mock_risk.evaluate_order.side_effect = [
            _blocked_verdict(),
            {"allowed": True, "checks": []},
        ]

        assert drain_signals(conn) == 2

        conn.rollback.assert_not_called()
        assert mock_risk.evaluate_order.call_count == 2
        assert mock_db.insert_signal_order.call_count == 1
        inserted = mock_db.insert_signal_order.call_args.kwargs
        assert inserted["client_order_id"] == client_order_id(
            UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"), bar2
        )
