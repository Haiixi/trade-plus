"""旧路径隔离回归：DEEPCOIN 不进入现货对账/用户流/强平，LIMIT+LIVE 仍拒非 DEEPCOIN。"""

from __future__ import annotations

import time
from decimal import Decimal
from unittest.mock import MagicMock, patch

from tradepulse_runtime.execution_engine import (
    db,
    engine,
    main,
    okx_user_stream,
    user_stream,
)
from tradepulse_runtime.execution_engine.live_broker import MarketFill


class _FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append((" ".join(str(sql).split()), params))

    def fetchall(self):
        return self.conn.fetchall_rows

    def fetchone(self):
        return self.conn.fetchone_rows.pop(0) if self.conn.fetchone_rows else None


class _FakeConn:
    def __init__(self, *, fetchall_rows=None, fetchone_rows=None):
        self.statements = []
        self.fetchall_rows = fetchall_rows or []
        self.fetchone_rows = list(fetchone_rows or [])

    def cursor(self, *args, **kwargs):
        return _FakeCursor(self)


def test_list_submitted_live_orders_excludes_deepcoin():
    conn = _FakeConn(fetchall_rows=[])
    assert db.list_submitted_live_orders(conn) == []
    sql, _ = conn.statements[0]
    assert "DEEPCOIN" in sql
    assert "<> 'DEEPCOIN'" in sql


def test_find_submitted_live_order_by_venue_order_id_excludes_deepcoin():
    conn = _FakeConn(fetchone_rows=[None])
    assert db.find_submitted_live_order_by_venue_order_id(conn, "55") is None
    sql, _ = conn.statements[0]
    assert "<> 'DEEPCOIN'" in sql


def test_list_liquidation_candidates_excludes_real_trade_tasks():
    db._reset_position_trade_task_schema_cache()
    db._trade_task_schema_cache.update(
        known=True, ready=True, checked_at=time.monotonic()
    )
    try:
        conn = _FakeConn(fetchall_rows=[])
        assert db.list_liquidation_candidates(conn) == []
        sql, _ = conn.statements[0]
        assert "LEFT JOIN trade_tasks t" in sql
        assert "execution_channel" in sql
        assert "<> 'REAL'" in sql
        assert "a.mode = 'PAPER'" in sql
    finally:
        db._reset_position_trade_task_schema_cache()


def test_limit_live_rejected_for_non_deepcoin_but_routed_for_deepcoin():
    conn = MagicMock()
    order = {
        "id": 11,
        "account_id": 3,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "BUY",
        "quantity": Decimal("0.01"),
        "price": Decimal("65000"),
        "order_type": "LIMIT",
        "limit_price": Decimal("65000"),
        "mode": "LIVE",
        "venue": "BINANCE",
        "connection_id": 9,
    }
    with (
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
        patch(
            "tradepulse_runtime.execution_engine.engine.real_execution.process_real_order"
        ) as real_path,
    ):
        engine.process_order(conn, order)
    reject.assert_called_once_with(conn, 11, "LIMIT_LIVE_NOT_ENABLED")
    real_path.assert_not_called()

    deepcoin_order = dict(order, venue="DEEPCOIN")
    with (
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
        patch(
            "tradepulse_runtime.execution_engine.engine.process_live_order"
        ) as spot_live,
        patch(
            "tradepulse_runtime.execution_engine.engine.real_execution.process_real_order"
        ) as real_path,
    ):
        engine.process_order(conn, deepcoin_order)
    reject.assert_not_called()
    spot_live.assert_not_called()
    real_path.assert_called_once_with(conn, deepcoin_order)


def test_binance_user_stream_ignores_deepcoin_order():
    payload = {
        "e": "executionReport",
        "i": "55",
        "X": "FILLED",
        "z": "1",
        "Z": "100",
    }
    order = {"id": 1, "venue": "DEEPCOIN", "mode": "LIVE", "status": "SUBMITTED"}
    with (
        patch(
            "tradepulse_runtime.execution_engine.user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=order,
        ),
        patch(
            "tradepulse_runtime.execution_engine.user_stream.apply_venue_decision"
        ) as applied,
    ):
        assert user_stream.handle_user_stream_event(MagicMock(), payload) is False
    applied.assert_not_called()


def test_okx_user_stream_ignores_deepcoin_order():
    payload = {
        "arg": {"channel": "orders"},
        "data": [
            {
                "ordId": "55",
                "state": "filled",
                "accFillSz": "1",
                "avgPx": "100",
            }
        ],
    }
    order = {"id": 1, "venue": "DEEPCOIN", "mode": "LIVE", "status": "SUBMITTED"}
    with (
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=order,
        ),
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.apply_venue_decision"
        ) as applied,
    ):
        assert okx_user_stream.handle_okx_user_stream_event(MagicMock(), payload) is False
    applied.assert_not_called()


def test_apply_live_fill_no_longer_name_error_and_passes_allocation_and_trade_task():
    conn = MagicMock()
    order = {
        "id": 41,
        "account_id": 7,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "BUY",
        "quantity": Decimal("0.001"),
        "allocation_id": 12,
        "trade_task_id": 77,
        "strategy_id": 3,
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
    }
    fill = MarketFill("88", Decimal("0.001"), Decimal("100"))
    events: list[tuple[str, object]] = []
    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.lock_execution_accounts",
            side_effect=lambda c, ids: events.append(("lock", tuple(ids))),
        ) as lock_accounts,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position",
            side_effect=lambda *a, **k: (
                events.append(("load", None)),
                (Decimal("1000"), Decimal("0"), Decimal("0")),
            )[1],
        ) as load_pos,
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as apply_fill,
    ):
        engine.apply_live_fill(conn, order, fill, venue="BINANCE")
    lock_accounts.assert_called_once_with(conn, [7])
    assert events[0] == ("lock", (7,))
    assert events[1][0] == "load"
    load_pos.assert_called_once_with(
        conn, 7, "BINANCE:SPOT:BTCUSDT", 12, trade_task_id=77
    )
    apply_fill.assert_called_once()
    kwargs = apply_fill.call_args.kwargs
    assert kwargs["allocation_id"] == 12
    assert kwargs["trade_task_id"] == 77
    assert kwargs["venue_order_id"] == "88"
    assert kwargs["venue"] == "BINANCE"


def test_apply_live_fill_resolves_trade_task_when_absent_in_order_dict():
    conn = MagicMock()
    order = {
        "id": 42,
        "account_id": 7,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "SELL",
        "quantity": Decimal("0.001"),
        "allocation_id": None,
        "strategy_id": None,
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
    }
    fill = MarketFill("89", Decimal("0.001"), Decimal("110"))
    events: list[tuple[str, object]] = []
    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.lock_execution_accounts",
            side_effect=lambda c, ids: events.append(("lock", tuple(ids))),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position",
            side_effect=lambda *a, **k: (
                events.append(("load", None)),
                (Decimal("1000"), Decimal("0.001"), Decimal("100")),
            )[1],
        ) as load_pos,
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as apply_fill,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_order_trade_task_id",
            side_effect=lambda c, oid: (
                events.append(("load_task", None)),
                88,
            )[1],
        ) as load_task,
    ):
        engine.apply_live_fill(conn, order, fill, venue="BINANCE")
    assert events[0] == ("lock", (7,))
    assert [event[0] for event in events[1:]] == ["load_task", "load"]
    load_task.assert_called_once_with(conn, 42)
    load_pos.assert_called_once_with(
        conn, 7, "BINANCE:SPOT:BTCUSDT", None, trade_task_id=88
    )
    assert apply_fill.call_args.kwargs["trade_task_id"] == 88


def test_real_reconcile_interval_default_and_env(monkeypatch):
    monkeypatch.delenv("REAL_RECONCILE_SEC", raising=False)
    assert main._real_reconcile_interval() == 5.0
    monkeypatch.setenv("REAL_RECONCILE_SEC", "2.5")
    assert main._real_reconcile_interval() == 2.5
    monkeypatch.setenv("REAL_RECONCILE_SEC", "bad")
    assert main._real_reconcile_interval() == 5.0
