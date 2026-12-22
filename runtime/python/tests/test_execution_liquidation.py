"""Forced-liquidation trigger rules and scan flow (mock, no database).

Covers the pure trigger predicate, the candidate filter, the per-position
transaction (insert LIQUIDATION order → apply margin fill → write refunded
margin → commit), failure isolation, and the main-loop throttling helper.

按设计文档的规划假设（用户尚未确认）：逐仓；按强平价成交、不收强平费、
剩余保证金退回现金；仅加密货币账户可开空和使用杠杆。
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from tradepulse_runtime.execution_engine import db, liquidation, main
from tradepulse_runtime.execution_engine.matching import PositionState

D = Decimal
CANDLE_TIME = datetime(2026, 12, 11, 8, 30, tzinfo=timezone.utc)
CANDLE_TIME_MS = int(CANDLE_TIME.timestamp() * 1000)


@pytest.fixture(autouse=True)
def _clear_trade_task_schema_cache():
    db._reset_position_trade_task_schema_cache()
    yield
    db._reset_position_trade_task_schema_cache()


class _SqlRecordingCursor:
    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self._conn.statements.append((" ".join(str(sql).split()), params))

    def fetchall(self):
        return []


class _SqlRecordingConn:
    def __init__(self):
        self.statements: list[tuple[str, object]] = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, *args, **kwargs):
        return _SqlRecordingCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _candidate(**overrides):
    row = {
        "position_id": 7,
        "account_id": 3,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "allocation_id": None,
        "direction": "LONG",
        "quantity": D("2"),
        "leverage": 2,
        "liquidation_price": D("50.5"),
        "strategy_id": 11,
        "trade_task_id": None,
        "account_mode": "PAPER",
        "account_asset_class": "CRYPTO",
        "instrument_asset_class": "CRYPTO",
    }
    row.update(overrides)
    return row


LONG_POSITION = PositionState(
    D("2"), D("100"), direction="LONG", leverage=2, margin=D("100")
)


# ---------------------------------------------------------------------------
# 1. Trigger predicate
# ---------------------------------------------------------------------------


def test_long_triggers_when_low_at_or_below_liquidation_price():
    assert liquidation.liquidation_triggered(
        "LONG", D("50.5"), {"open_time": CANDLE_TIME, "high": D("101"), "low": D("50.5")}
    )
    assert liquidation.liquidation_triggered(
        "LONG", D("50.5"), {"open_time": CANDLE_TIME, "high": D("101"), "low": D("50")}
    )


def test_long_not_triggered_when_low_above_liquidation_price():
    assert not liquidation.liquidation_triggered(
        "LONG", D("50.5"), {"open_time": CANDLE_TIME, "high": D("101"), "low": D("51")}
    )


def test_short_triggers_when_high_at_or_above_liquidation_price():
    assert liquidation.liquidation_triggered(
        "SHORT", D("149.5"), {"open_time": CANDLE_TIME, "high": D("149.5"), "low": D("90")}
    )
    assert liquidation.liquidation_triggered(
        "SHORT", D("149.5"), {"open_time": CANDLE_TIME, "high": D("150"), "low": D("90")}
    )


def test_short_not_triggered_when_high_below_liquidation_price():
    assert not liquidation.liquidation_triggered(
        "SHORT", D("149.5"), {"open_time": CANDLE_TIME, "high": D("149"), "low": D("90")}
    )


def test_trigger_requires_candle_and_high_low():
    assert not liquidation.liquidation_triggered("LONG", D("50.5"), None)
    assert not liquidation.liquidation_triggered(
        "LONG", D("50.5"), {"open_time": CANDLE_TIME, "high": None, "low": D("40")}
    )
    assert not liquidation.liquidation_triggered(
        "LONG", D("50.5"), {"open_time": CANDLE_TIME, "high": D("101"), "low": None}
    )


# ---------------------------------------------------------------------------
# 2. Candidate filter
# ---------------------------------------------------------------------------


def test_participation_requires_leverage_above_one_or_short():
    assert liquidation.participates_in_liquidation(
        direction="LONG", leverage=2, liquidation_price=D("50.5"), quantity=D("1"),
        account_mode="PAPER",
    )
    assert liquidation.participates_in_liquidation(
        direction="SHORT", leverage=1, liquidation_price=D("199.5"), quantity=D("1"),
        account_mode="PAPER",
    )
    # 1x long never participates, even with a stale liquidation price.
    assert not liquidation.participates_in_liquidation(
        direction="LONG", leverage=1, liquidation_price=D("50"), quantity=D("1"),
        account_mode="PAPER",
    )


def test_participation_requires_paper_mode_price_and_quantity():
    base = dict(
        direction="LONG", leverage=2, liquidation_price=D("50.5"), quantity=D("1"),
        account_mode="PAPER",
    )
    live = dict(base, account_mode="LIVE")
    no_price = dict(base, liquidation_price=None)
    zero_qty = dict(base, quantity=D("0"))
    assert not liquidation.participates_in_liquidation(**live)
    assert not liquidation.participates_in_liquidation(**no_price)
    assert not liquidation.participates_in_liquidation(**zero_qty)


# ---------------------------------------------------------------------------
# 3. Scan flow
# ---------------------------------------------------------------------------


def test_scan_returns_zero_without_touching_new_columns_when_schema_not_ready():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=False,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates"
        ) as candidates,
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low"
        ) as candle,
    ):
        assert liquidation.run_liquidation_scan(conn) == 0

    candidates.assert_not_called()
    candle.assert_not_called()


def test_scan_skips_untriggered_position_without_write_transaction():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            return_value=[_candidate()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low",
            return_value={"open_time": CANDLE_TIME, "high": D("101"), "low": D("60")},
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_margin_position"
        ) as load_position,
        patch(
            "tradepulse_runtime.execution_engine.db.insert_liquidation_order"
        ) as insert,
        patch(
            "tradepulse_runtime.execution_engine.db.apply_margin_fill"
        ) as fill,
        patch("tradepulse_runtime.execution_engine.db.set_order_margin") as set_margin,
    ):
        assert liquidation.run_liquidation_scan(conn) == 0

    load_position.assert_not_called()
    insert.assert_not_called()
    fill.assert_not_called()
    set_margin.assert_not_called()
    conn.commit.assert_not_called()


def test_scan_liquidates_triggered_position_with_expected_order_fields():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            return_value=[_candidate()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low",
            return_value={"open_time": CANDLE_TIME, "high": D("101"), "low": D("50.5")},
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_margin_position",
            return_value=(D("900"), LONG_POSITION),
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.insert_liquidation_order",
            return_value=42,
        ) as insert,
        patch(
            "tradepulse_runtime.execution_engine.db.apply_margin_fill"
        ) as fill,
        patch("tradepulse_runtime.execution_engine.db.set_order_margin") as set_margin,
    ):
        assert liquidation.run_liquidation_scan(conn) == 1

    insert_kwargs = insert.call_args.kwargs
    assert insert_kwargs["side"] == "SELL"
    assert insert_kwargs["quantity"] == D("2")
    assert insert_kwargs["price"] == D("50.5")
    assert insert_kwargs["direction"] == "LONG"
    assert insert_kwargs["position_effect"] == "CLOSE"
    assert insert_kwargs["leverage"] == 2
    assert insert_kwargs["order_source"] == "LIQUIDATION"
    assert insert_kwargs["status"] == "NEW"
    assert insert_kwargs["mode"] == "PAPER"
    assert insert_kwargs["auto_executed"] is False
    assert insert_kwargs["strategy_id"] == 11
    assert insert_kwargs["allocation_id"] is None
    assert insert_kwargs["trade_task_id"] is None
    assert insert_kwargs["client_order_id"] == f"liq:7:{CANDLE_TIME_MS}"

    # 2x long at 100: released 100 + pnl (50.5-100)*2 = -99 → refund 1.
    fill.assert_called_once()
    args = fill.call_args.args
    assert args[1] == 42
    assert args[2] == 3
    assert args[3] == "BINANCE:SPOT:BTCUSDT"
    assert args[4] == D("2")
    assert args[5] == D("50.5")
    assert args[6] == D("901")
    assert args[7].quantity == D("0")
    fill_kwargs = fill.call_args.kwargs
    assert fill_kwargs["direction"] == "LONG"
    assert fill_kwargs["position_effect"] == "CLOSE"
    assert fill_kwargs["leverage"] == 2
    assert fill_kwargs["order_margin"] is None
    assert fill_kwargs["trade_task_id"] is None

    set_margin.assert_called_once_with(conn, 42, D("1.0"))
    conn.commit.assert_called_once()


def test_scan_takes_account_gate_before_load_margin_position():
    conn = MagicMock()
    events: list[tuple[str, object]] = []
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            return_value=[_candidate()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low",
            return_value={"open_time": CANDLE_TIME, "high": D("101"), "low": D("50.5")},
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.lock_execution_accounts",
            side_effect=lambda c, ids: events.append(("lock", tuple(ids))),
        ) as lock_accounts,
        patch(
            "tradepulse_runtime.execution_engine.db.load_margin_position",
            side_effect=lambda *a, **k: (
                events.append(("load", None)),
                (D("900"), LONG_POSITION),
            )[1],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.insert_liquidation_order",
            return_value=42,
        ),
        patch("tradepulse_runtime.execution_engine.db.apply_margin_fill"),
        patch("tradepulse_runtime.execution_engine.db.set_order_margin"),
    ):
        assert liquidation.run_liquidation_scan(conn) == 1

    lock_accounts.assert_called_once_with(conn, [3])
    assert events == [("lock", (3,)), ("load", None)]


def _zero_position(direction: str) -> PositionState:
    return PositionState(D("0"), D("0"), direction=direction, leverage=2)


def test_scan_skips_position_deleted_between_query_and_lock():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            return_value=[_candidate()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low",
            return_value={"open_time": CANDLE_TIME, "high": D("101"), "low": D("50")},
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_margin_position",
            return_value=(D("900"), _zero_position("LONG")),
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.insert_liquidation_order"
        ) as insert,
        patch("tradepulse_runtime.execution_engine.db.apply_margin_fill") as fill,
    ):
        assert liquidation.run_liquidation_scan(conn) == 0

    insert.assert_not_called()
    fill.assert_not_called()
    conn.commit.assert_not_called()


def test_scan_does_not_touch_live_account_positions():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            return_value=[_candidate(account_mode="LIVE")],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low"
        ) as candle,
        patch(
            "tradepulse_runtime.execution_engine.db.insert_liquidation_order"
        ) as insert,
    ):
        assert liquidation.run_liquidation_scan(conn) == 0

    candle.assert_not_called()
    insert.assert_not_called()


def test_scan_isolates_failures_and_continues_with_next_position():
    conn = MagicMock()
    bad = _candidate(position_id=1, instrument_id="BINANCE:SPOT:BADUSDT")
    good = _candidate(position_id=2, instrument_id="BINANCE:SPOT:OKUSDT")

    def _candle(conn_arg, instrument_id):
        if instrument_id.endswith("BADUSDT"):
            raise RuntimeError("boom")
        return {"open_time": CANDLE_TIME, "high": D("101"), "low": D("50.5")}

    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            return_value=[bad, good],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low",
            side_effect=_candle,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_margin_position",
            return_value=(D("900"), LONG_POSITION),
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.insert_liquidation_order",
            return_value=42,
        ) as insert,
        patch("tradepulse_runtime.execution_engine.db.apply_margin_fill"),
        patch("tradepulse_runtime.execution_engine.db.set_order_margin"),
    ):
        assert liquidation.run_liquidation_scan(conn) == 1

    insert.assert_called_once()
    assert insert.call_args.kwargs["client_order_id"].startswith("liq:2:")
    conn.rollback.assert_called_once()
    conn.commit.assert_called_once()


def test_scan_returns_zero_when_candidate_query_fails():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            side_effect=RuntimeError("db down"),
        ),
    ):
        assert liquidation.run_liquidation_scan(conn) == 0

    conn.rollback.assert_called_once()


def test_duplicate_client_order_id_releases_locks_and_skips():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.list_liquidation_candidates",
            return_value=[_candidate()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low",
            return_value={"open_time": CANDLE_TIME, "high": D("101"), "low": D("50.5")},
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.load_margin_position",
            return_value=(D("900"), LONG_POSITION),
        ),
        patch(
            "tradepulse_runtime.execution_engine.db.insert_liquidation_order",
            return_value=None,
        ),
        patch("tradepulse_runtime.execution_engine.db.apply_margin_fill") as fill,
    ):
        assert liquidation.run_liquidation_scan(conn) == 0

    fill.assert_not_called()
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Main-loop throttling
# ---------------------------------------------------------------------------


def test_throttle_skips_scan_inside_interval():
    conn = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.main.run_liquidation_scan"
    ) as scan:
        assert main._maybe_run_liquidation_scan(conn, 100.0, 96.0, 5.0) == 96.0

    scan.assert_not_called()
    conn.rollback.assert_not_called()


def test_throttle_runs_scan_when_due():
    conn = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.main.run_liquidation_scan",
        return_value=2,
    ) as scan:
        assert main._maybe_run_liquidation_scan(conn, 100.0, 94.0, 5.0) == 100.0

    scan.assert_called_once_with(conn)


def test_scan_interval_env_override_and_default(monkeypatch):
    monkeypatch.delenv("LIQUIDATION_SCAN_SEC", raising=False)
    assert main._liquidation_scan_interval() == 5.0
    monkeypatch.setenv("LIQUIDATION_SCAN_SEC", "0.25")
    assert main._liquidation_scan_interval() == 0.25
    monkeypatch.setenv("LIQUIDATION_SCAN_SEC", "not-a-number")
    assert main._liquidation_scan_interval() == 5.0


def test_scan_exception_is_contained_and_rolled_back():
    conn = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.main.run_liquidation_scan",
        side_effect=RuntimeError("boom"),
    ):
        assert main._maybe_run_liquidation_scan(conn, 100.0, 0.0, 5.0) == 100.0

    conn.rollback.assert_called_once()


# ---------------------------------------------------------------------------
# 5. R18-3: V66 trade-scope schema confirmation in the liquidation scan
# ---------------------------------------------------------------------------


def test_list_liquidation_candidates_ready_uses_trade_task_column_without_probe():
    conn = _SqlRecordingConn()
    db._trade_task_schema_cache.update(
        known=True, ready=True, checked_at=time.monotonic()
    )

    with patch.object(db, "_trade_task_columns_present") as probe:
        assert db.list_liquidation_candidates(conn) == []

    probe.assert_not_called()
    sql, _ = conn.statements[0]
    assert "p.trade_task_id" in sql
    assert "NULL::bigint AS trade_task_id" not in sql


def test_list_liquidation_candidates_unconfirmed_fresh_probe_true_uses_trade_task_column():
    conn = _SqlRecordingConn()
    db._trade_task_schema_cache.update(
        known=True, ready=False, checked_at=time.monotonic()
    )

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        assert db.list_liquidation_candidates(conn) == []

    probe.assert_called_once()
    assert db._trade_task_schema_cache["ready"] is True
    sql, _ = conn.statements[0]
    assert "p.trade_task_id" in sql
    assert "NULL::bigint AS trade_task_id" not in sql


def test_list_liquidation_candidates_confirmed_absent_returns_null_attribution():
    conn = _SqlRecordingConn()

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, False)
    ) as probe:
        assert db.list_liquidation_candidates(conn) == []

    probe.assert_called_once()
    assert db._trade_task_schema_cache["ready"] is False
    sql, _ = conn.statements[0]
    assert "NULL::bigint AS trade_task_id" in sql
    assert "p.trade_task_id" not in sql


def test_list_liquidation_candidates_probe_error_raises_controlled_wait():
    conn = _SqlRecordingConn()
    db._trade_task_schema_cache.update(
        known=True, ready=False, checked_at=time.monotonic()
    )

    with patch.object(
        db, "_trade_task_columns_present", side_effect=RuntimeError("catalog down")
    ) as probe:
        with pytest.raises(db.TradeScopeSchemaNotReady):
            db.list_liquidation_candidates(conn)

    probe.assert_called_once()
    assert conn.statements == []
    assert db._trade_task_schema_cache["known"] is True
    assert db._trade_task_schema_cache["ready"] is False


def test_scan_skips_round_when_trade_scope_schema_unknown_and_rolls_back():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.db._trade_task_columns_present",
            side_effect=RuntimeError("catalog down"),
        ) as probe,
        patch(
            "tradepulse_runtime.execution_engine.db.load_latest_candle_high_low"
        ) as candle,
    ):
        assert liquidation.run_liquidation_scan(conn) == 0

    probe.assert_called_once()
    candle.assert_not_called()
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
