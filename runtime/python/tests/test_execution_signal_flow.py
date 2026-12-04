"""Unit tests for execution_engine signal → order helpers."""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from tradepulse_runtime.execution_engine import db, signal_flow
from tradepulse_runtime.execution_engine.db import RiskStatesUnavailable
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
