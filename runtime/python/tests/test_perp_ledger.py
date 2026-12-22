"""永续成交账务纯计算单元测试：规格 §5.4 数值例子与校验失败。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradepulse_runtime.execution_engine import db, perp_ledger
from tradepulse_runtime.execution_engine.perp_ledger import (
    BookingError,
    PerpPosition,
    compute_perp_fill,
    merge_intent_totals,
    parse_fill,
)

D = Decimal


def _intent(**overrides):
    row = {
        "client_order_id": "TP000000001000000001",
        "venue_order_id": "ord-1",
        "direction": "LONG",
        "position_effect": "OPEN",
        "leverage": 5,
        "contracts": D("3"),
        "contract_value": D("0.001"),
        "filled_contracts": D("0"),
    }
    row.update(overrides)
    return row


def _fill(**overrides):
    row = {
        "tradeId": "t1",
        "ordId": "ord-1",
        "clOrdId": "TP000000001000000001",
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
    }
    row.update(overrides)
    return row


def test_long_open_partial_close_full_close_numeric_example():
    cash = D("1000")
    intent = _intent(position_effect="OPEN")
    opened = compute_perp_fill(intent=intent, fill=_fill(), cash=cash, position=None)

    # 开多 3 张 @100000，费 0.09：base 0.003 BTC，名义 300，保证金 60
    assert opened.fill.base_qty == D("0.003")
    assert opened.order_margin_add == D("60")
    assert opened.realized_pnl == D("0")
    assert opened.cash == D("939.91")  # 1000 - 60 - 0.09
    assert opened.position == PerpPosition(
        quantity=D("0.003"),
        avg_price=D("100000"),
        direction="LONG",
        leverage=5,
        margin=D("60"),
    )

    open_totals = merge_intent_totals(
        filled_contracts=0,
        avg_fill_px=None,
        fee_total=0,
        realized_pnl=0,
        add_contracts=opened.fill.contracts,
        fill_px=opened.fill.price,
        add_fee=opened.fill.fee,
        add_realized_pnl=opened.realized_pnl,
    )
    assert open_totals.filled_contracts == D("3")
    assert open_totals.avg_fill_px == D("100000")
    assert open_totals.fee_total == D("0.09")
    assert open_totals.realized_pnl == D("0")

    partial_intent = _intent(position_effect="CLOSE", filled_contracts=D("0"))
    partial = compute_perp_fill(
        intent=partial_intent,
        fill=_fill(
            tradeId="t2",
            fillPx="110000",
            fillSz="1",
            fee="0.033",
            side="sell",
            posSide="long",
        ),
        cash=opened.cash,
        position=opened.position,
    )
    # 部分平多 1 张 @110000，费 0.033：释放 20，盈亏 10，现金 +29.967
    assert partial.fill.base_qty == D("0.001")
    assert partial.order_margin_add == D("0")
    assert partial.realized_pnl == D("10")
    assert partial.cash - opened.cash == D("29.967")
    assert partial.position == PerpPosition(
        quantity=D("0.002"),
        avg_price=D("100000"),
        direction="LONG",
        leverage=5,
        margin=D("40"),
    )

    final_intent = _intent(position_effect="CLOSE", filled_contracts=D("1"))
    final = compute_perp_fill(
        intent=final_intent,
        fill=_fill(
            tradeId="t3",
            fillPx="110000",
            fillSz="2",
            fee="0.066",
            side="sell",
            posSide="long",
        ),
        cash=partial.cash,
        position=partial.position,
    )
    # 平多 2 张 @110000，费 0.066：释放 40，盈亏 20，现金 +59.934，持仓删除
    assert final.realized_pnl == D("20")
    assert final.cash - partial.cash == D("59.934")
    assert final.position is None
    net = final.cash - cash
    assert net == D("29.811")  # 盈亏 30 - 手续费 0.189
    assert net == D("30") - D("0.189")


def test_short_open_and_close_numeric_example():
    intent_open = _intent(direction="SHORT", position_effect="OPEN")
    opened = compute_perp_fill(
        intent=intent_open,
        fill=_fill(side="sell", posSide="short", fee="0.09"),
        cash=D("1000"),
        position=None,
    )
    assert opened.position == PerpPosition(
        quantity=D("0.003"),
        avg_price=D("100000"),
        direction="SHORT",
        leverage=5,
        margin=D("60"),
    )
    assert opened.cash == D("939.91")

    close_intent = _intent(direction="SHORT", position_effect="CLOSE", filled_contracts=D("1"))
    closed = compute_perp_fill(
        intent=close_intent,
        fill=_fill(
            tradeId="t2",
            fillPx="90000",
            fillSz="1",
            fee="0.03",
            side="buy",
            posSide="short",
        ),
        cash=opened.cash,
        position=opened.position,
    )
    # 空头均价 100000 跌到 90000：盈亏 (100000-90000)*0.001=10；释放 20；费 0.03
    assert closed.realized_pnl == D("10")
    assert closed.cash - opened.cash == D("29.97")
    assert closed.position is not None
    assert closed.position.quantity == D("0.002")
    assert closed.position.margin == D("40")


def test_close_fill_without_local_position_raises_position_missing():
    intent = _intent(position_effect="CLOSE")
    close_fill = _fill(fillSz="1", side="sell", posSide="long")
    with pytest.raises(BookingError) as exc:
        compute_perp_fill(
            intent=intent, fill=close_fill, cash=D("1000"), position=None
        )
    assert exc.value.code == "POSITION_MISSING"

    zero_position = PerpPosition(
        quantity=D("0"),
        avg_price=D("0"),
        direction="LONG",
        leverage=5,
        margin=D("0"),
    )
    with pytest.raises(BookingError) as exc:
        compute_perp_fill(
            intent=intent, fill=close_fill, cash=D("1000"), position=zero_position
        )
    assert exc.value.code == "POSITION_MISSING"


def test_close_fill_exceeding_local_position_raises_overclose():
    intent = _intent(position_effect="CLOSE")
    position = PerpPosition(
        quantity=D("0.001"),
        avg_price=D("100000"),
        direction="LONG",
        leverage=5,
        margin=D("20"),
    )
    # 成交 2 张 -> base 0.002 > 本地 0.001
    with pytest.raises(BookingError) as exc:
        compute_perp_fill(
            intent=intent,
            fill=_fill(fillSz="2", side="sell", posSide="long", fee="0.066"),
            cash=D("1000"),
            position=position,
        )
    assert exc.value.code == "OVERCLOSE"


def test_close_fill_position_direction_mismatch_raises():
    intent = _intent(position_effect="CLOSE")
    short_position = PerpPosition(
        quantity=D("0.003"),
        avg_price=D("100000"),
        direction="SHORT",
        leverage=5,
        margin=D("60"),
    )
    with pytest.raises(BookingError) as exc:
        compute_perp_fill(
            intent=intent,
            fill=_fill(fillSz="1", side="sell", posSide="long"),
            cash=D("1000"),
            position=short_position,
        )
    assert exc.value.code == "POSITION_DIRECTION_MISMATCH"


def test_fill_validation_rejects_unsupported_fee_overfill_and_mismatches():
    intent = _intent()
    with pytest.raises(BookingError) as exc:
        compute_perp_fill(
            intent=intent,
            fill=_fill(feeCcy="BTC"),
            cash=D("1000"),
            position=None,
        )
    assert exc.value.code == "FEE_CCY_UNSUPPORTED"

    with pytest.raises(BookingError) as exc:
        compute_perp_fill(
            intent=_intent(filled_contracts=D("2")),
            fill=_fill(fillSz="2"),
            cash=D("1000"),
            position=None,
        )
    assert exc.value.code == "OVERFILL"

    for field, value, code in (
        ("clOrdId", "TP000000001000000999", "CL_ORD_ID_MISMATCH"),
        ("ordId", "ord-other", "ORD_ID_MISMATCH"),
        ("side", "sell", "DIRECTION_MISMATCH"),
        ("posSide", "short", "DIRECTION_MISMATCH"),
        ("fillSz", "1.5", "FILL_SIZE_INVALID"),
        ("fillSz", "0", "FILL_SIZE_INVALID"),
        ("fillPx", "0", "FILL_INVALID"),
        ("fee", "-0.01", "FILL_INVALID"),
        ("tradeId", "", "FILL_INVALID"),
    ):
        with pytest.raises(BookingError) as exc:
            parse_fill(intent, _fill(**{field: value}))
        assert exc.value.code == code, (field, value)


def test_duplicate_trade_id_is_skipped_before_booking():
    """apply_perp_fill 在锁意图后先按 (venue, tradeId) 检查重复：直接回滚跳过。"""

    class _Cursor:
        def __init__(self, conn):
            self.conn = conn
            self._rows = []

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            text = " ".join(str(sql).split())
            self.conn.statements.append((text, params))
            if "current_setting('lock_timeout')" in text:
                self._rows = [{"previous_timeout": "3s"}]
            elif "FROM order_submit_intents WHERE id" in text:
                self._rows = [("intent", params)]
            elif "FROM fills" in text and "venue = 'DEEPCOIN'" in text:
                self._rows = [{"exists": 1}]
            else:
                self._rows = []

        def fetchone(self):
            if not self._rows:
                return None
            item = self._rows.pop(0)
            if isinstance(item, tuple) and item and item[0] == "intent":
                return {
                    "id": 1,
                    "order_id": 10,
                    "client_order_id": "TP000000001000000001",
                    "account_id": 2,
                    "trade_task_id": None,
                    "allocation_id": None,
                    "connection_id": 3,
                    "venue": "DEEPCOIN",
                    "inst_id": "BTC-USDT-SWAP",
                    "market_instrument_id": "BINANCE:SWAP:BTC-USDT",
                    "direction": "LONG",
                    "position_effect": "OPEN",
                    "order_type": "MARKET",
                    "leverage": 5,
                    "contracts": D("3"),
                    "contract_value": D("0.001"),
                    "planned_base_qty": D("0.003"),
                    "limit_price": None,
                    "spec_json": {},
                    "state": "OPEN",
                    "venue_order_id": "ord-1",
                    "filled_contracts": D("0"),
                    "avg_fill_px": None,
                    "fee_total": D("0"),
                    "fee_ccy": None,
                    "realized_pnl": D("0"),
                    "send_attempts": 1,
                    "last_submitted_at": None,
                    "cancel_requested_at": None,
                    "cancel_sent_at": None,
                    "last_reason": None,
                    "last_detail": None,
                    "raw_last_response": None,
                    "created_at": None,
                    "updated_at": None,
                }
            return item

    class _Conn:
        def __init__(self):
            self.statements = []
            self.commits = 0
            self.rollbacks = 0

        def cursor(self, *args, **kwargs):
            return _Cursor(self)

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    conn = _Conn()
    result = db.apply_perp_fill(conn, 1, _fill())
    assert result == "DUPLICATE"
    assert conn.rollbacks == 1
    assert conn.commits == 0
    # 门前 unlocked 读意图 → 账户门（无桶键）→ 门后 FOR UPDATE 重读 →
    # 重复检查；无账户/持仓/成交写入。
    assert len(conn.statements) == 7
    assert conn.statements[0][0].startswith(
        "SELECT id, account_id, allocation_id, trade_task_id"
    )
    assert conn.statements[1] == (
        "SELECT current_setting('lock_timeout') AS previous_timeout",
        None,
    )
    assert conn.statements[2] == ("SET LOCAL lock_timeout = '3s'", None)
    assert conn.statements[3][0] == (
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))"
    )
    assert conn.statements[3][1] == ("tradepulse:execution-account:v1:2",)
    assert conn.statements[4] == (
        "SELECT set_config('lock_timeout', %s, true)",
        ("3s",),
    )
    assert "FOR UPDATE" in conn.statements[5][0]
    assert all(
        "execution-bucket" not in str(params)
        for _, params in conn.statements
    )
    assert all("INSERT INTO fills" not in sql for sql, _ in conn.statements)
    assert all("UPDATE accounts" not in sql for sql, _ in conn.statements)


def test_booking_held_on_unsupported_fee_and_overfill_in_db_function(monkeypatch):
    """入账校验失败：回滚该笔并置意图 BOOKING_HELD、保留原始回执。"""

    monkeypatch.setattr(db, "position_trade_task_schema_ready", lambda conn: False)

    class _Cursor:
        def __init__(self, conn):
            self.conn = conn
            self._responses = []
            self.rowcount = 0

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            text = " ".join(str(sql).split())
            self.conn.statements.append((text, params))
            if "current_setting('lock_timeout')" in text:
                self._responses = [{"previous_timeout": "3s"}]
            elif "FROM order_submit_intents WHERE id" in text:
                intent = {
                    "id": 1,
                    "order_id": 10,
                    "client_order_id": "TP000000001000000001",
                    "account_id": 2,
                    "trade_task_id": None,
                    "allocation_id": None,
                    "connection_id": 3,
                    "venue": "DEEPCOIN",
                    "inst_id": "BTC-USDT-SWAP",
                    "market_instrument_id": "BINANCE:SWAP:BTC-USDT",
                    "direction": "LONG",
                    "position_effect": "OPEN",
                    "order_type": "MARKET",
                    "leverage": 5,
                    "contracts": D("3"),
                    "contract_value": D("0.001"),
                    "planned_base_qty": D("0.003"),
                    "limit_price": None,
                    "spec_json": {},
                    "state": "OPEN",
                    "venue_order_id": "ord-1",
                    "filled_contracts": D("0"),
                    "avg_fill_px": None,
                    "fee_total": D("0"),
                    "fee_ccy": None,
                    "realized_pnl": D("0"),
                    "send_attempts": 1,
                    "last_submitted_at": None,
                    "cancel_requested_at": None,
                    "cancel_sent_at": None,
                    "last_reason": None,
                    "last_detail": None,
                    "raw_last_response": None,
                    "created_at": None,
                    "updated_at": None,
                }
                self._responses = [intent]
            elif "FROM fills" in text and "venue = 'DEEPCOIN'" in text:
                self._responses = [None]
            elif "UPDATE order_submit_intents" in text:
                self.rowcount = 1
                self._responses = []
            elif "SELECT cash FROM accounts" in text:
                self._responses = [{"cash": D("1000")}]
            elif "SELECT strategy_id FROM orders" in text:
                self._responses = [{"strategy_id": None}]
            elif "FROM positions" in text:
                self._responses = [None]
            else:
                self._responses = []

        def fetchone(self):
            return self._responses.pop(0) if self._responses else None

    class _Conn:
        def __init__(self):
            self.statements = []
            self.commits = 0
            self.rollbacks = 0

        def cursor(self, *args, **kwargs):
            return _Cursor(self)

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    # 非 USDT 手续费
    conn1 = _Conn()
    result1 = db.apply_perp_fill(conn1, 1, _fill(feeCcy="BTC"))
    assert result1 == "HELD"
    held_updates = [
        (sql, params) for sql, params in conn1.statements if "UPDATE order_submit_intents" in sql
    ]
    assert len(held_updates) == 1
    assert "BOOKING_HELD" in held_updates[0][1]
    assert conn1.commits >= 1
    assert not any("INSERT INTO fills" in sql for sql, _ in conn1.statements)

    # 超量成交
    conn2 = _Conn()
    result2 = db.apply_perp_fill(conn2, 1, _fill(fillSz="5"))
    assert result2 == "HELD"
    held_updates2 = [
        (sql, params) for sql, params in conn2.statements if "UPDATE order_submit_intents" in sql
    ]
    assert len(held_updates2) == 1
    assert "BOOKING_HELD" in held_updates2[0][1]
    assert not any("INSERT INTO fills" in sql for sql, _ in conn2.statements)


def test_booking_held_on_close_fill_without_local_position_in_db_function(monkeypatch):
    """CLOSE 意图 + 本地无持仓：apply_perp_fill 回滚该笔并置 BOOKING_HELD，零账务写入。"""

    monkeypatch.setattr(db, "position_trade_task_schema_ready", lambda conn: False)

    class _Cursor:
        def __init__(self, conn):
            self.conn = conn
            self._responses = []
            self.rowcount = 0

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            text = " ".join(str(sql).split())
            self.conn.statements.append((text, params))
            if "current_setting('lock_timeout')" in text:
                self._responses = [{"previous_timeout": "3s"}]
            elif "FROM order_submit_intents WHERE id" in text:
                self._responses = [
                    {
                        "id": 1,
                        "order_id": 10,
                        "client_order_id": "TP000000001000000001",
                        "account_id": 2,
                        "trade_task_id": None,
                        "allocation_id": None,
                        "connection_id": 3,
                        "venue": "DEEPCOIN",
                        "inst_id": "BTC-USDT-SWAP",
                        "market_instrument_id": "BINANCE:SWAP:BTC-USDT",
                        "direction": "LONG",
                        "position_effect": "CLOSE",
                        "order_type": "MARKET",
                        "leverage": 5,
                        "contracts": D("3"),
                        "contract_value": D("0.001"),
                        "planned_base_qty": D("0.003"),
                        "limit_price": None,
                        "spec_json": {},
                        "state": "OPEN",
                        "venue_order_id": "ord-1",
                        "filled_contracts": D("0"),
                        "avg_fill_px": None,
                        "fee_total": D("0"),
                        "fee_ccy": None,
                        "realized_pnl": D("0"),
                        "send_attempts": 1,
                        "last_submitted_at": None,
                        "cancel_requested_at": None,
                        "cancel_sent_at": None,
                        "last_reason": None,
                        "last_detail": None,
                        "raw_last_response": None,
                        "created_at": None,
                        "updated_at": None,
                    }
                ]
            elif "FROM fills" in text and "venue = 'DEEPCOIN'" in text:
                self._responses = [None]
            elif "UPDATE order_submit_intents" in text:
                self.rowcount = 1
                self._responses = []
            elif "SELECT cash FROM accounts" in text:
                self._responses = [{"cash": D("1000")}]
            elif "SELECT strategy_id FROM orders" in text:
                self._responses = [{"strategy_id": None}]
            elif "FROM positions" in text:
                self._responses = [None]
            else:
                self._responses = []

        def fetchone(self):
            return self._responses.pop(0) if self._responses else None

    class _Conn:
        def __init__(self):
            self.statements = []
            self.commits = 0
            self.rollbacks = 0

        def cursor(self, *args, **kwargs):
            return _Cursor(self)

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    conn = _Conn()
    fill = _fill(
        tradeId="t-close",
        fillSz="1",
        side="sell",
        posSide="long",
        fee="0.03",
    )
    assert db.apply_perp_fill(conn, 1, fill) == "HELD"
    held_updates = [
        (sql, params)
        for sql, params in conn.statements
        if "UPDATE order_submit_intents" in sql
    ]
    assert len(held_updates) == 1
    params = held_updates[0][1]
    assert "BOOKING_HELD" in params
    assert "POSITION_MISSING" in params
    # 保留原始回执
    assert any(param and "t-close" in str(param) for param in params)
    assert conn.rollbacks >= 1
    forbidden = (
        "UPDATE accounts",
        "INSERT INTO fills",
        "INSERT INTO positions",
        "UPDATE positions",
        "DELETE FROM positions",
    )
    assert not any(
        any(token in sql for token in forbidden) for sql, _ in conn.statements
    )
