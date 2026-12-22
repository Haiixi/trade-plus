"""真实执行状态机单元测试（patch 掉 HTTP 与 DB 的纯逻辑）。"""

from __future__ import annotations

import copy
import inspect
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from tradepulse_runtime.execution_engine import (
    admission_api,
    db,
    deepcoin,
    matching,
    real_execution,
)
from tradepulse_runtime.execution_engine.admission_api import (
    AdmissionVerdict,
    Authorization,
    ConsumeVerdict,
)
from tradepulse_runtime.execution_engine.deepcoin import (
    Accepted,
    DeepcoinCredentials,
    ReadFailed,
    ReadResult,
    Rejected,
    Unknown,
)

D = Decimal
NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
REAL_NOW = datetime.now(timezone.utc)
PERMIT_TOKEN = "A" * 32


@pytest.fixture(autouse=True)
def _freeze_real_execution_clock(monkeypatch):
    """冻结生产时钟，避免 pytest 收集与执行间隔让授权/门禁用例过期或漂移。"""
    frozen_micros = int(REAL_NOW.timestamp() * 1_000_000)
    monkeypatch.setattr(real_execution, "_now_micros", lambda: frozen_micros)
    monkeypatch.setattr(real_execution, "_now_utc", lambda: REAL_NOW)


MARKET = "BINANCE:SWAP:BTC-USDT"
CREDS = DeepcoinCredentials("r20-test-key", "r20-test-secret-key", "r20-test-passphrase")

SPEC = {
    "ctVal": "0.001",
    "ctValCcy": "BTC",
    "lotSz": "1",
    "minSz": "1",
    "tickSz": "0.1",
    "maxMktSz": "200000",
    "maxLmtSz": "200000",
    "lever": "125",
    "state": "live",
    "quoteCcy": "USDT",
    "ctType": "linear",
}


class FakeConn:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0
        self._after_rollback_hooks = []

    def add_after_rollback(self, hook):
        self._after_rollback_hooks.append(hook)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1
        hooks = self._after_rollback_hooks
        self._after_rollback_hooks = []
        for hook in hooks:
            hook()


class FakeClient:
    def __init__(self):
        self.calls = []
        self.place_results = []
        self.cancel_results = []
        self.get_order_results = []
        self.list_pending_results = []
        self.list_fills_results = []
        self.list_history_results = []
        self.get_balances_results = []
        self.get_positions_results = []
        self.balances = [
            {"ccy": "USDT", "equity": "100000", "availBal": "100000"}
        ]
        self.positions = []

    @staticmethod
    def _next(queue, default):
        if queue:
            return queue.pop(0)
        return default

    def place_order(self, payload):
        self.calls.append(("place_order", copy.deepcopy(payload)))
        return self._next(self.place_results, Unknown("NO_SCRIPTED_RESULT"))

    def cancel_order(self, inst_id, ord_id):
        self.calls.append(("cancel_order", inst_id, ord_id))
        return self._next(self.cancel_results, Unknown("NO_SCRIPTED_RESULT"))

    def get_order(self, inst_id, ord_id):
        self.calls.append(("get_order", inst_id, ord_id))
        return self._next(self.get_order_results, ReadResult([]))

    def get_balances(self):
        self.calls.append(("get_balances",))
        return self._next(
            self.get_balances_results,
            ReadResult([dict(row) for row in self.balances]),
        )

    def get_positions(self, inst_id=None):
        self.calls.append(("get_positions", inst_id))
        return self._next(
            self.get_positions_results,
            ReadResult(copy.deepcopy(self.positions)),
        )

    def list_pending(self, inst_id=None):
        self.calls.append(("list_pending", inst_id))
        return self._next(self.list_pending_results, ReadResult([]))

    def list_fills(self, inst_id, ord_id=None, begin_ms=None, end_ms=None):
        self.calls.append(("list_fills", inst_id, ord_id, begin_ms))
        return self._next(self.list_fills_results, ReadResult([]))

    def list_history(self, inst_id):
        self.calls.append(("list_history", inst_id))
        return self._next(self.list_history_results, ReadResult([]))

    # 第 22 轮：UNKNOWN 可续扫的页级原语（复用既有结果队列，每条结果视为一页）。
    @staticmethod
    def _page_rows(outcome):
        data = outcome.data if isinstance(outcome, ReadResult) else outcome
        if isinstance(data, list):
            return list(data)
        if isinstance(data, dict):
            return [data]
        return []

    def pending_page(self, inst_id=None, index=1):
        self.calls.append(("list_pending", inst_id, index))
        outcome = self._next(self.list_pending_results, ReadResult([]))
        if isinstance(outcome, ReadFailed):
            return outcome
        rows = self._page_rows(outcome)
        return deepcoin.PageResult(
            rows=rows, full=len(rows) >= deepcoin.PAGE_LIMIT
        )

    def fills_window_page(self, inst_id, ord_id, begin_ms, end_ms):
        self.calls.append(("list_fills", inst_id, ord_id, begin_ms))
        outcome = self._next(self.list_fills_results, ReadResult([]))
        if isinstance(outcome, ReadFailed):
            return outcome
        rows = self._page_rows(outcome)
        return deepcoin.PageResult(
            rows=rows, full=len(rows) >= deepcoin.PAGE_LIMIT
        )

    def history_page(self, inst_id, after=None):
        self.calls.append(("list_history", inst_id, after))
        outcome = self._next(self.list_history_results, ReadResult([]))
        if isinstance(outcome, ReadFailed):
            return outcome
        rows = [row for row in self._page_rows(outcome) if isinstance(row, dict)]
        last_ord_id = str(rows[-1].get("ordId") or "") if rows else None
        return deepcoin.HistoryPage(
            rows=rows,
            full=len(rows) >= deepcoin.PAGE_LIMIT,
            last_ord_id=last_ord_id,
        )


class FakeDb:
    def __init__(self):
        self.account = {
            "id": 2,
            "user_id": 1,
            "mode": "LIVE",
            "asset_class": "CRYPTO",
            "currency": "USDT",
            "status": "ACTIVE",
            "venue": "DEEPCOIN",
            "category": "CRYPTO",
            "updated_at": NOW,
        }
        self.connection = {
            "id": 3,
            "public_id": "c",
            "user_id": 1,
            "account_id": 2,
            "venue": "DEEPCOIN",
            "network": "MAINNET",
            "status": "ACTIVE",
            "status_reason": None,
            "last_verified_at": NOW,
        }
        self.tasks = {
            7: {
                "id": 7,
                "user_id": 1,
                "account_id": 2,
                "strategy_id": 4,
                "subscription_id": 5,
                "allocation_id": None,
                "instrument_id": MARKET,
                "bar_interval": "1h",
                "amount": D("1000"),
                "enabled": True,
                "suspended_reason": None,
                "archived": False,
                "execution_channel": "REAL",
                "execution_connection_id": 3,
                "updated_at": NOW,
            }
        }
        self.subscription = {
            "id": 5,
            "strategy_id": 4,
            "user_id": 1,
            "instrument_id": MARKET,
            "interval": "1h",
            "status": "ACTIVE",
            "execution_json": {"mode": "LIVE"},
            "updated_at": NOW,
        }
        self.strategy = {
            "id": 4,
            "user_id": 1,
            "asset_class": "CRYPTO",
            "status": "ACTIVE",
            "updated_at": NOW,
        }
        self.risk_state = {
            "account_id": 2,
            "kill_triggered_at": None,
            "kill_reason": None,
            "cooldown_until": None,
            "updated_at": NOW,
        }
        self.risk_limits = [
            {"id": 1, "scope": "SYSTEM", "owner_id": None, "updated_at": NOW}
        ]
        self.allocation = None
        self.execution_mode = None
        self.candle = {
            "instrument_id": MARKET,
            "interval": "1h",
            "open_time": REAL_NOW - timedelta(seconds=60),
            "close": D("100000"),
            "as_of": REAL_NOW,
        }
        self.exchange = {
            "equity": "100000",
            "available": "100000",
            "positions": [],
            "pendingOrders": [],
        }
        self.position_rows_override = None
        self.bucket_used = D("0")
        self.orders = {}
        self.intents = {}
        self.fills = []
        self.seen_trades = set()
        self.client = FakeClient()
        self.position = matching.PositionState(
            D("0.003"), D("100000"), direction="LONG", leverage=5, margin=D("60")
        )
        self.position_quantity_override = None
        self.raise_unique_on_bind = False
        self.raise_unique_on_manual_bind = False
        # 模拟 UniqueViolation 回滚后、fallback 写入前另一事务并发推进意图。
        self.concurrent_after_unique_rollback = None
        self.apply_results = {}
        self.conn = FakeConn()
        self.consume_calls: list[tuple[int, str]] = []
        self.consume_rollbacks: list[int] = []
        self.consume_result: ConsumeVerdict | None = None
        self.consume_effect = None
        self.lock_statements: list[str] = []
        self.locks_before_consume: list[str] | None = None
        self.gate_calls: list[int] = []

    def record_lock(self, statement: str) -> None:
        self.lock_statements.append(statement)

    def acquire_intent_bucket_gate(self, conn, intent_id):
        intent_id = int(intent_id)
        self.gate_calls.append(intent_id)
        intent = self.intents.get(intent_id)
        key = "unknown"
        if intent is not None:
            task = self.tasks.get(int(intent.get("trade_task_id") or 0))
            account_id = intent.get("account_id")
            strategy_id = task.get("strategy_id") if task else None
            if account_id is not None and strategy_id is not None:
                key = db.bucket_gate_key(account_id, strategy_id)
        self.record_lock(
            f"SELECT pg_advisory_xact_lock(hashtextextended('{key}', 0))"
        )
        return ()

    def authorization(self):
        expires = (REAL_NOW + timedelta(minutes=5)).isoformat()
        return Authorization(
            token=PERMIT_TOKEN,
            expires_at=expires,
            gate={
                "version": 2,
                "exchange": copy.deepcopy(self.exchange),
            },
        )

    def consume_order(self, order_id, token):
        self.consume_calls.append((int(order_id), token))
        self.consume_rollbacks.append(self.conn.rollbacks)
        self.locks_before_consume = list(self.lock_statements)
        if self.consume_effect is not None:
            result = self.consume_effect(self, order_id, token)
            if result is not None:
                return result
        if self.consume_result is not None:
            return self.consume_result
        return self._consume_cas(order_id, token)

    def _consume_cas(self, order_id, token):
        intent = next(
            (
                item
                for item in self.intents.values()
                if int(item["order_id"]) == int(order_id)
            ),
            None,
        )
        if intent is None:
            return ConsumeVerdict(False, "ADMISSION_PERMIT_INVALID", "intent missing")
        if str(intent.get("state") or "").upper() != "PENDING":
            return ConsumeVerdict(False, "ADMISSION_PERMIT_INVALID", "intent not PENDING")
        if str(intent.get("admission_token") or "") != str(token):
            return ConsumeVerdict(False, "ADMISSION_PERMIT_INVALID", "token mismatch")
        if intent.get("admission_revoked_at") is not None:
            return ConsumeVerdict(False, "ADMISSION_PERMIT_REVOKED", "revoked")
        if intent.get("admission_consumed_at") is not None:
            return ConsumeVerdict(False, "ADMISSION_PERMIT_CONSUMED", "consumed")
        expires = intent.get("admission_expires_at")
        if isinstance(expires, datetime):
            expires_micros = int(expires.timestamp() * 1_000_000)
            if expires_micros <= real_execution._now_micros():
                return ConsumeVerdict(False, "ADMISSION_PERMIT_EXPIRED", "expired")
        intent["state"] = "SENDING"
        intent["send_attempts"] = int(intent.get("send_attempts") or 0) + 1
        intent["last_submitted_at"] = NOW
        intent["admission_consumed_at"] = NOW
        return ConsumeVerdict(True)

    # -- data helpers -----------------------------------------------------

    def add_order(self, order_id=10, **overrides):
        row = {
            "id": order_id,
            "account_id": 2,
            "instrument_id": "BINANCE:SWAP:BTC-USDT",
            "side": "BUY",
            "quantity": D("0.003"),
            "price": D("100000"),
            "status": "NEW",
            "mode": "LIVE",
            "strategy_id": None,
            "allocation_id": None,
            "trade_task_id": 7,
            "connection_id": 3,
            "venue": "DEEPCOIN",
            "venue_order_id": None,
            "reject_reason": None,
            "order_type": "MARKET",
            "limit_price": None,
        }
        row.update(overrides)
        self.orders[int(order_id)] = row
        return row

    def add_intent(self, intent_id=1, order_id=10, **overrides):
        row = {
            "id": intent_id,
            "order_id": order_id,
            "client_order_id": "TP000000001000000001",
            "account_id": 2,
            "trade_task_id": 7,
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
            "ref_price": D("100000"),
            "est_margin": D("60"),
            "spec_json": dict(SPEC),
            "state": "PENDING",
            "venue_order_id": None,
            "filled_contracts": D("0"),
            "avg_fill_px": None,
            "fee_total": D("0"),
            "fee_ccy": None,
            "realized_pnl": D("0"),
            "send_attempts": 0,
            "last_submitted_at": None,
            "submit_prepared_at": None,
            "submit_started_at": None,
            "cancel_requested_at": None,
            "cancel_sent_at": None,
            "last_reason": None,
            "last_detail": None,
            "raw_last_response": None,
            "admission_token": PERMIT_TOKEN,
            "admission_issued_at": REAL_NOW,
            "admission_expires_at": REAL_NOW + timedelta(seconds=30),
            "admission_consumed_at": None,
            "admission_revoked_at": None,
            "admission_revoked_reason": None,
            "admission_snapshot": None,
            "created_at": NOW - timedelta(seconds=5),
            "updated_at": NOW - timedelta(seconds=5),
        }
        row.update(overrides)
        self.intents[int(intent_id)] = row
        order = self.orders.get(int(order_id))
        if order is not None and row["state"] != "PENDING":
            order["status"] = {
                "FILLED": "FILLED",
                "CANCELED": "CANCELLED",
                "REJECTED": "REJECTED",
            }.get(row["state"], "SUBMITTED")
        return row

    # -- db function fakes ------------------------------------------------

    def load_submit_intent(self, conn, order_id, *, for_update=False):
        if for_update:
            self.record_lock(
                "SELECT * FROM order_submit_intents WHERE order_id = %s FOR UPDATE"
            )
        for intent in self.intents.values():
            if int(intent["order_id"]) == int(order_id):
                return copy.deepcopy(intent)
        return None

    def load_submit_intent_by_id(self, conn, intent_id, *, for_update=False):
        if for_update:
            self.record_lock(
                "SELECT * FROM order_submit_intents WHERE id = %s FOR UPDATE"
            )
        intent = self.intents.get(int(intent_id))
        return copy.deepcopy(intent) if intent is not None else None

    def update_submit_intent(
        self, conn, intent_id, *, expected_state=None, expected_states=None, **fields
    ):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(fields.get("state") or "").upper() == "BOOKING_HELD":
            sources: list[str] = []
            if expected_state is not None:
                sources.append(str(expected_state).upper())
            if expected_states is not None:
                sources.extend(str(state).upper() for state in expected_states)
            if not sources:
                raise ValueError(
                    "state=BOOKING_HELD requires explicit expected_state/expected_states CAS"
                )
            if any(state not in db.BOOKING_HELD_SOURCE_STATES for state in sources):
                raise ValueError(
                    "state=BOOKING_HELD cannot transition from disallowed states: "
                    f"{sources}"
                )
        if expected_state is not None and intent["state"] != expected_state:
            return False
        if expected_states is not None and intent["state"] not in expected_states:
            return False
        if self.raise_unique_on_bind and fields.get("venue_order_id") is not None:
            if self.concurrent_after_unique_rollback is not None:
                hook = self.concurrent_after_unique_rollback
                self.concurrent_after_unique_rollback = None
                self.conn.add_after_rollback(lambda: hook(self))
            import psycopg

            raise psycopg.errors.UniqueViolation("duplicate venue_order_id")
        for key, value in fields.items():
            intent[key] = copy.deepcopy(value)
        return True

    def mark_intent_cancel_sending(self, conn, intent_id):
        intent = self.intents.get(int(intent_id))
        if intent is None or intent["state"] != "CANCEL_PENDING":
            return False
        intent["state"] = "CANCEL_SENDING"
        intent["cancel_sent_at"] = NOW
        return True

    def reject_unsent_sending_intent(self, conn, intent_id, reason, detail=None):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(intent.get("state") or "").upper() != "SENDING":
            return False
        if intent.get("venue_order_id") is not None:
            return False
        intent["state"] = "REJECTED"
        intent["last_reason"] = reason[:64]
        intent["last_detail"] = (detail or "")[:4000] or None
        return True

    def mark_submit_prepared(self, conn, intent_id):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(intent.get("state") or "").upper() != "SENDING":
            return False
        if intent.get("venue_order_id") is not None:
            return False
        if intent.get("submit_prepared_at") is not None:
            return False
        if intent.get("submit_started_at") is not None:
            return False
        intent["submit_prepared_at"] = NOW
        return True

    def mark_submit_started(self, conn, intent_id):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(intent.get("state") or "").upper() != "SENDING":
            return False
        if intent.get("venue_order_id") is not None:
            return False
        if intent.get("submit_prepared_at") is None:
            return False
        if intent.get("submit_started_at") is not None:
            return False
        intent["state"] = "UNKNOWN"
        intent["submit_started_at"] = NOW
        intent["last_reason"] = "SUBMIT_IN_FLIGHT"
        intent["last_detail"] = "external POST about to start; never resend"
        return True

    def reject_prepared_sending_intent(self, conn, intent_id, reason, detail=None):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(intent.get("state") or "").upper() != "SENDING":
            return False
        if intent.get("venue_order_id") is not None:
            return False
        if intent.get("submit_prepared_at") is None:
            return False
        if intent.get("submit_started_at") is not None:
            return False
        intent["state"] = "REJECTED"
        intent["last_reason"] = reason[:64]
        intent["last_detail"] = (detail or "")[:4000] or None
        return True

    def escalate_unknown_to_manual_review(self, conn, intent_id, reason, detail, raw):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(intent.get("state") or "").upper() != "UNKNOWN":
            return False
        intent["state"] = "MANUAL_REVIEW"
        intent["last_reason"] = reason[:64]
        intent["last_detail"] = (detail or "")[:4000] or None
        intent["raw_last_response"] = copy.deepcopy(raw)
        return True

    def reject_manual_review_intent(self, conn, intent_id, reason, detail=None):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(intent.get("state") or "").upper() != "MANUAL_REVIEW":
            return False
        if intent.get("venue_order_id") is not None:
            return False
        if D(str(intent.get("filled_contracts") or 0)) != 0:
            return False
        intent["state"] = "REJECTED"
        intent["last_reason"] = reason[:64]
        intent["last_detail"] = (detail or "")[:4000] or None
        return True

    def bind_manual_review_intent(self, conn, intent_id, venue_order_id, raw):
        intent = self.intents.get(int(intent_id))
        if intent is None:
            return False
        if str(intent.get("state") or "").upper() != "MANUAL_REVIEW":
            return False
        if intent.get("venue_order_id") is not None:
            return False
        if self.raise_unique_on_manual_bind:
            import psycopg

            raise psycopg.errors.UniqueViolation("duplicate venue_order_id")
        intent["state"] = "OPEN"
        intent["venue_order_id"] = str(venue_order_id)
        intent["last_reason"] = None
        intent["last_detail"] = None
        intent["raw_last_response"] = copy.deepcopy(raw)
        return True

    def mark_submitted(self, conn, order_id):
        order = self.orders.get(int(order_id))
        if order is None or order["status"] != "NEW":
            return False
        self.record_lock(
            "UPDATE orders SET status = 'SUBMITTED' WHERE id = %s AND status = 'NEW'"
        )
        order["status"] = "SUBMITTED"
        return True

    def reject_order(self, conn, order_id, reason):
        order = self.orders.get(int(order_id))
        if order is None:
            return
        if order["status"] in ("NEW", "SUBMITTED"):
            order["status"] = "REJECTED"
            order["reject_reason"] = reason[:4000]

    def set_order_status(self, conn, order_id, status, reject_reason=None):
        order = self.orders.get(int(order_id))
        if order is None:
            return False
        order["status"] = status
        if reject_reason is not None:
            order["reject_reason"] = reject_reason
        return True

    def set_order_venue_binding(self, conn, order_id, venue_order_id, venue="DEEPCOIN"):
        order = self.orders.get(int(order_id))
        if order is None:
            return
        order["venue_order_id"] = venue_order_id
        order["venue"] = venue

    def load_connection(self, conn, connection_id):
        return dict(self.connection) if int(connection_id) == 3 else None

    def load_trade_task(self, conn, trade_task_id):
        task = self.tasks.get(int(trade_task_id))
        return dict(task) if task is not None else None

    def real_intent_conflict(
        self, conn, *, account_id, inst_id, trade_task_id, exclude_intent_id
    ):
        for intent in self.intents.values():
            if int(intent["id"]) == int(exclude_intent_id):
                continue
            if int(intent["account_id"]) != int(account_id):
                continue
            if intent["inst_id"] != inst_id:
                continue
            if intent["state"] not in ("FILLED", "CANCELED", "REJECTED") and (
                intent.get("trade_task_id") != trade_task_id
            ):
                return "D3_TRADE_OCCUPIED"
        for intent in self.intents.values():
            if int(intent["id"]) == int(exclude_intent_id):
                continue
            if (
                int(intent["account_id"]) == int(account_id)
                and intent["inst_id"] == inst_id
                and intent.get("trade_task_id") == trade_task_id
                and intent["state"]
                in ("SENDING", "UNKNOWN", "MANUAL_REVIEW", "BOOKING_HELD")
            ):
                return "UNKNOWN_ORDER_PENDING"
        return None

    def load_margin_position(
        self,
        conn,
        account_id,
        instrument_id,
        allocation_id,
        direction,
        trade_task_id=None,
        *,
        for_update=True,
    ):
        if for_update:
            self.record_lock("SELECT cash FROM accounts WHERE id = %s FOR UPDATE")
            self.record_lock(
                "SELECT quantity, avg_price, direction, leverage, margin "
                "FROM positions WHERE account_id = %s AND instrument_id = %s "
                "AND allocation_id IS NOT DISTINCT FROM %s::bigint "
                "AND direction = %s FOR UPDATE"
            )
        return D("1000"), self.position

    def list_reconcile_intents(self, conn, limit=50, *, after_id=None):
        # 与真实 db.list_reconcile_intents 一致：MANUAL_REVIEW 人工终态不自动处理。
        items = []
        for item in sorted(self.intents.values(), key=lambda row: int(row["id"])):
            state = str(item.get("state") or "").upper()
            if state in ("PENDING", "REJECTED", "MANUAL_REVIEW"):
                continue
            if after_id is not None and int(item["id"]) <= int(after_id):
                continue
            items.append(copy.deepcopy(item))
        return items[:limit]

    def apply_perp_fill(self, conn, intent_id, fill):
        trade_id = str(fill.get("tradeId") or "")
        if trade_id in self.seen_trades:
            return "DUPLICATE"
        scripted = self.apply_results.get(trade_id)
        if scripted:
            self.apply_results.pop(trade_id, None)
            if scripted == "HELD":
                intent = self.intents[int(intent_id)]
                current = str(intent.get("state") or "").upper()
                if current in db.BOOKING_HELD_SOURCE_STATES:
                    intent["state"] = "BOOKING_HELD"
                    return "HELD"
                return "HELD_CONFLICT"
        self.seen_trades.add(trade_id)
        intent = self.intents[int(intent_id)]
        fill_sz = D(str(fill.get("fillSz")))
        old_filled = D(str(intent.get("filled_contracts") or 0))
        new_filled = old_filled + fill_sz
        fill_px = D(str(fill.get("fillPx")))
        old_avg = intent.get("avg_fill_px")
        if old_filled > 0 and old_avg is not None:
            new_avg = (old_filled * D(str(old_avg)) + fill_sz * fill_px) / new_filled
        else:
            new_avg = fill_px
        intent["filled_contracts"] = new_filled
        intent["avg_fill_px"] = new_avg
        intent["fee_total"] = D(str(intent.get("fee_total") or 0)) + D(str(fill.get("fee") or 0))
        intent["fee_ccy"] = fill.get("feeCcy")
        if str(intent.get("position_effect")) == "CLOSE":
            intent["realized_pnl"] = D(str(intent.get("realized_pnl") or 0))
        self.fills.append(copy.deepcopy(fill))
        return "APPLIED"


@pytest.fixture()
def harness(monkeypatch):
    fake = FakeDb()
    for name in (
        "load_submit_intent",
        "load_submit_intent_by_id",
        "acquire_intent_bucket_gate",
        "update_submit_intent",
        "mark_intent_cancel_sending",
        "reject_unsent_sending_intent",
        "mark_submit_prepared",
        "mark_submit_started",
        "reject_prepared_sending_intent",
        "escalate_unknown_to_manual_review",
        "reject_manual_review_intent",
        "bind_manual_review_intent",
        "mark_submitted",
        "reject_order",
        "set_order_status",
        "set_order_venue_binding",
        "load_connection",
        "load_trade_task",
        "real_intent_conflict",
        "load_margin_position",
        "list_reconcile_intents",
        "apply_perp_fill",
    ):
        monkeypatch.setattr(real_execution.db, name, getattr(fake, name))
    monkeypatch.setattr(
        real_execution, "_load_creds_for_intent", lambda conn, intent: CREDS
    )
    monkeypatch.setattr(
        real_execution, "_make_deepcoin_client", lambda http, creds: fake.client
    )
    monkeypatch.setattr(
        real_execution.admission_api,
        "evaluate_order",
        lambda oid: AdmissionVerdict(
            True, [{"code": "OK", "passed": True}], None, fake.authorization()
        ),
    )
    monkeypatch.setattr(
        real_execution.admission_api, "consume_order", fake.consume_order
    )
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    fake.conn = FakeConn()
    return fake


_DB_FUNCTIONS = (
    "load_submit_intent",
    "load_submit_intent_by_id",
    "acquire_intent_bucket_gate",
    "update_submit_intent",
    "mark_intent_cancel_sending",
    "reject_unsent_sending_intent",
    "mark_submit_prepared",
    "mark_submit_started",
    "reject_prepared_sending_intent",
    "escalate_unknown_to_manual_review",
    "reject_manual_review_intent",
    "bind_manual_review_intent",
    "mark_submitted",
    "reject_order",
    "set_order_status",
    "set_order_venue_binding",
    "load_connection",
    "load_trade_task",
    "real_intent_conflict",
    "load_margin_position",
    "list_reconcile_intents",
    "apply_perp_fill",
)


def _switch_fake(fake):
    for name in _DB_FUNCTIONS:
        setattr(real_execution.db, name, getattr(fake, name))
    real_execution._make_deepcoin_client = lambda http, creds: fake.client
    real_execution.admission_api.evaluate_order = lambda oid, f=fake: AdmissionVerdict(
        True, [{"code": "OK", "passed": True}], None, f.authorization()
    )
    real_execution.admission_api.consume_order = fake.consume_order
    return fake


def _place_calls(fake):
    return [call for call in fake.client.calls if call[0] == "place_order"]


def _intent_identity_row(fake, intent_id=1):
    intent = _intent_row(fake, intent_id)
    if str(intent.get("direction") or "").upper() == "LONG":
        side, pos_side = (
            ("buy", "long")
            if str(intent.get("position_effect") or "").upper() == "OPEN"
            else ("sell", "long")
        )
    else:
        side, pos_side = (
            ("sell", "short")
            if str(intent.get("position_effect") or "").upper() == "OPEN"
            else ("buy", "short")
        )
    return {
        "side": side,
        "posSide": pos_side,
        "ordType": "limit"
        if str(intent.get("order_type") or "").upper() == "LIMIT"
        else "market",
        "sz": str(intent.get("contracts")),
    }


def _with_identity(fake, row, **overrides):
    out = {
        "instId": "BTC-USDT-SWAP",
        "clOrdId": "TP000000001000000001",
        **_intent_identity_row(fake),
    }
    out.update(row)
    out.update(overrides)
    return out


def _order_row(fake, order_id=10):
    return fake.orders[int(order_id)]


def _intent_row(fake, intent_id=1):
    return fake.intents[int(intent_id)]


# ---------------------------------------------------------------------------
# 提交路径
# ---------------------------------------------------------------------------


def test_normal_consume_posts_once_send_attempts_one_and_no_claim_rollback(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.place_results.append(Accepted("9001", {}))
    real_execution.process_real_order(fake.conn, order)
    assert len(_place_calls(fake)) == 1
    assert _order_row(fake)["status"] == "SUBMITTED"
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "9001"
    assert intent["send_attempts"] == 1
    assert intent["last_submitted_at"] == NOW
    assert intent["admission_consumed_at"] == NOW
    assert fake.consume_calls == [(10, PERMIT_TOKEN)]
    # consume HTTP 调用期间 claim 事务不得回滚（仍持有 orders 行锁）。
    assert fake.consume_rollbacks == [0]
    assert fake.conn.rollbacks == 0


@pytest.mark.parametrize(
    "position_effect,side",
    [("OPEN", "BUY"), ("CLOSE", "SELL")],
)
def test_consume_preceded_only_by_bucket_gate_no_claim_row_lock(
    harness, position_effect, side
):
    fake = harness
    order = fake.add_order(side=side)
    fake.add_intent(position_effect=position_effect)
    fake.client.place_results.append(Accepted("9001", {}))
    # claim 只取独立命名空间的会话级租约，不再对 orders 取任何行锁。
    for fn in (db.claim_one, db.claim_public_id):
        source = inspect.getsource(fn)
        assert "FOR UPDATE" not in source
        assert "SKIP LOCKED" not in source
        assert "pg_try_advisory_lock" in source
        assert "ORDER_CLAIM_LEASE_PREFIX" in source
    assert "pg_advisory_unlock" in db._ORDER_CLAIM_RELEASE_SQL
    assert "hashtextextended(%s::text, 0)" in db._ORDER_CLAIM_RELEASE_SQL
    assert db.ORDER_CLAIM_LEASE_PREFIX != db.BUCKET_GATE_PREFIX
    assert db.order_claim_key(10) == "tradepulse:execution-order-claim:v1:10"

    real_execution.process_real_order(fake.conn, order)
    assert fake.consume_calls == [(10, PERMIT_TOKEN)]
    # claim 阶段不留下任何业务行锁：consume 前 locks 记录为空。
    assert fake.locks_before_consume == []
    assert fake.gate_calls == [1]
    # 写阶段第一个锁事件是桶 advisory gate；mark_submitted 的 orders 行锁
    # 只能出现在 gate 之后。
    assert fake.lock_statements == [
        "SELECT pg_advisory_xact_lock("
        "hashtextextended('tradepulse:execution-bucket:v1:2:4', 0))",
        "UPDATE orders SET status = 'SUBMITTED' WHERE id = %s AND status = 'NEW'",
    ]


def test_consume_busy_rolls_back_keeps_new_pending_zero_place_then_retries(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.consume_result = ConsumeVerdict(
        False, "ADMISSION_CONSUME_BUSY", "consume lock wait timeout or deadlock"
    )
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "NEW"
    assert _order_row(fake)["reject_reason"] is None
    intent = _intent_row(fake)
    assert intent["state"] == "PENDING"
    assert intent["last_reason"] is None
    assert intent["last_detail"] is None
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    assert fake.consume_calls == [(10, PERMIT_TOKEN)]
    assert fake.consume_rollbacks == [0]
    assert fake.conn.rollbacks == 1
    assert fake.conn.commits == 0

    # 下一轮重新 claim/准入/consume 正常成功，不留下 REJECTED 或 BUSY 痕迹。
    fake.consume_result = None
    fake.client.place_results.append(Accepted("9001", {}))
    real_execution.process_real_order(fake.conn, order)
    assert len(_place_calls(fake)) == 1
    assert _order_row(fake)["status"] == "SUBMITTED"
    assert _intent_row(fake)["state"] == "OPEN"
    assert _intent_row(fake)["send_attempts"] == 1


def test_consume_rejected_marks_order_and_intent_rejected_zero_place(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.consume_result = ConsumeVerdict(False, "TASK_CHANGED", "交易门禁已变更")
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "REJECTED"
    assert _order_row(fake)["reject_reason"] == "TASK_CHANGED"
    intent = _intent_row(fake)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "TASK_CHANGED"
    assert intent["last_detail"] == "交易门禁已变更"
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    assert fake.consume_calls == [(10, PERMIT_TOKEN)]
    assert fake.consume_rollbacks == [0]


def test_consume_unavailable_when_pending_rejects_zero_place(harness):
    """第 22 轮新协议：consume 超时且 Java 未提交时，原子拒绝 CAS 成功
    （意图仍 PENDING）才把订单与意图一起 REJECTED；0 POST。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.consume_result = ConsumeVerdict(
        False, "ADMISSION_CONSUME_UNAVAILABLE", "consume request timeout"
    )
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "REJECTED"
    assert _order_row(fake)["reject_reason"] == "ADMISSION_CONSUME_UNAVAILABLE"
    intent = _intent_row(fake)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "ADMISSION_CONSUME_UNAVAILABLE"
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    assert fake.consume_calls == [(10, PERMIT_TOKEN)]
    # 原子拒绝：先意图 CAS 并提交，未进入后续发送/对账。
    assert fake.conn.commits == 1
    assert fake.conn.rollbacks == 0


def test_consume_unavailable_but_db_already_sending_consumed_posts_once(harness):
    """第 22 轮新协议：consume UNAVAILABLE 后原子拒绝 CAS 影响 0 行（意图
    已是本次令牌的已消费 SENDING）→ 回滚认领后重读，走单一「继续发送」路径，
    仍只 POST 一次。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.place_results.append(Accepted("9001", {}))

    def lose_response_after_commit(f, order_id, token):
        result = f._consume_cas(order_id, token)
        assert result.allowed is True
        return ConsumeVerdict(
            False, "ADMISSION_CONSUME_UNAVAILABLE", "response lost after commit"
        )

    fake.consume_effect = lose_response_after_commit
    real_execution.process_real_order(fake.conn, order)
    assert len(_place_calls(fake)) == 1
    assert _order_row(fake)["status"] == "SUBMITTED"
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "9001"
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert fake.consume_calls == [(10, PERMIT_TOKEN)]
    # consume HTTP 期间未回滚；CAS 0 行后回滚一次再重读继续发送。
    assert fake.consume_rollbacks == [0]
    assert fake.conn.rollbacks == 1


def test_consume_allowed_but_db_not_sending_rolls_back_without_send(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.consume_result = ConsumeVerdict(True)
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "NEW"
    assert _intent_row(fake)["state"] == "PENDING"
    assert fake.consume_calls == [(10, PERMIT_TOKEN)]
    assert fake.conn.rollbacks == 1


def test_admission_denied_rejects_zero_external(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setattr(
        real_execution.admission_api,
        "evaluate_order",
        lambda oid: AdmissionVerdict(
            False,
            [{"code": "RISK_LIMIT_BREACH", "passed": False, "messageZh": "超过限额"}],
            None,
        ),
    )
    real_execution.process_real_order(fake.conn, order)
    assert fake.client.calls == []
    assert _order_row(fake)["status"] == "REJECTED"
    assert _order_row(fake)["reject_reason"] == "ADMISSION_DENIED:RISK_LIMIT_BREACH"
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == "RISK_LIMIT_BREACH"


def test_admission_unavailable_is_fail_closed(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setattr(
        real_execution.admission_api,
        "evaluate_order",
        lambda oid: AdmissionVerdict(
            False, [{"code": "ADMISSION_UNAVAILABLE", "passed": False}], None
        ),
    )
    real_execution.process_real_order(fake.conn, order)
    assert fake.client.calls == []
    assert _order_row(fake)["reject_reason"] == "ADMISSION_DENIED:ADMISSION_UNAVAILABLE"
    assert _intent_row(fake)["state"] == "REJECTED"


@pytest.mark.parametrize(
    "code",
    [
        "REAL_SUBMIT_DISARMED",
        "TASK_NOT_REAL",
        "ROUTE_CONNECTION_NOT_OWNED",
        "ROUTE_CONNECTION_ACCOUNT_MISMATCH",
        "ROUTE_CONNECTION_VENUE",
        "ROUTE_CONNECTION_NETWORK",
        "ROUTE_CONNECTION_NOT_ACTIVE",
        "ACCOUNT_FROZEN",
        "ACCOUNT_NOT_LIVE",
        "RISK_KILL_SWITCH",
        "RISK_LIMIT_BREACH",
        "STRATEGY_MISMATCH",
        "SUBSCRIPTION_MISMATCH",
        "INSTRUMENT_NOT_MAPPED",
        "LEVERAGE_MISMATCH",
        "MARGIN_INSUFFICIENT",
        "D3_TRADE_OCCUPIED",
        "UNKNOWN_ORDER_PENDING",
        "VENUE_POSITION_UNATTRIBUTED",
        "VENUE_ORDER_UNATTRIBUTED",
        "POSITION_NOT_OWNED",
        "VENUE_POSITION_INSUFFICIENT",
    ],
)
def test_admission_failure_matrix_rejects_zero_external_writes(
    harness, monkeypatch, code
):
    """Java 准入失败码矩阵在 Python 提交路径同样零外写、订单/意图 REJECTED。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setattr(
        real_execution.admission_api,
        "evaluate_order",
        lambda oid: AdmissionVerdict(
            False,
            [{"code": code, "passed": False, "messageZh": "测试拒绝"}],
            None,
        ),
    )
    real_execution.process_real_order(fake.conn, order)
    assert fake.client.calls == []
    assert _order_row(fake)["status"] == "REJECTED"
    assert _order_row(fake)["reject_reason"] == f"ADMISSION_DENIED:{code}"
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == code


def test_submit_switch_off_rejects_zero_external(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "false")
    real_execution.process_real_order(fake.conn, order)
    assert fake.client.calls == []
    assert _order_row(fake)["reject_reason"] == "DEEPCOIN_SUBMIT_DISABLED"
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == "DEEPCOIN_SUBMIT_DISABLED"


def test_submit_non_loopback_without_allow_mainnet_is_disabled(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", "https://api.deepcoin.com")
    real_execution.process_real_order(fake.conn, order)
    assert fake.client.calls == []
    assert _order_row(fake)["reject_reason"] == "DEEPCOIN_SUBMIT_DISABLED"
    # 显式 ALLOW_MAINNET 后才允许通过本地守卫（但不真的发网络：client 被替换）
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "true")
    fake.client.place_results.append(Accepted("ord-9", {}))
    order2 = fake.add_order(order_id=11)
    fake.add_intent(intent_id=2, order_id=11)
    real_execution.process_real_order(fake.conn, order2)
    assert len(_place_calls(fake)) == 1


def test_invalid_client_order_id_rejected_before_admission(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent(client_order_id="bad-id")
    called = []
    monkeypatch.setattr(
        real_execution.admission_api,
        "evaluate_order",
        lambda oid: called.append(oid) or AdmissionVerdict(True, [], None),
    )
    real_execution.process_real_order(fake.conn, order)
    assert called == []
    assert fake.client.calls == []
    assert _order_row(fake)["reject_reason"] == "CLIENT_ORDER_ID_INVALID"
    assert _intent_row(fake)["state"] == "REJECTED"


def test_local_guard_route_invalid_and_mismatch(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.connection["status"] = "INVALID"
    real_execution.process_real_order(fake.conn, order)
    assert _order_row(fake)["reject_reason"] == "ROUTE_INVALID"
    assert fake.client.calls == []

    fake2 = _switch_fake(FakeDb())
    order2 = fake2.add_order()
    fake2.add_intent()
    # wrong order mode
    order2["mode"] = "PAPER"
    real_execution.process_real_order(fake2.conn, order2)
    assert _order_row(fake2)["reject_reason"] == "ROUTE_MISMATCH"


def test_local_guard_task_disabled_and_d3_conflicts(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.tasks[7]["enabled"] = False
    real_execution.process_real_order(fake.conn, order)
    assert _order_row(fake)["reject_reason"] == "TASK_DISABLED"
    assert fake.client.calls == []

    fake.tasks[7]["enabled"] = True
    # 其它交易的非终态意图 -> D3_TRADE_OCCUPIED
    fake.add_intent(
        intent_id=2,
        order_id=20,
        trade_task_id=8,
        state="OPEN",
        client_order_id="TP000000001000000002",
    )
    order2 = fake.add_order(order_id=11)
    fake.add_intent(intent_id=3, order_id=11)
    real_execution.process_real_order(fake.conn, order2)
    assert _order_row(fake, 11)["reject_reason"] == "D3_TRADE_OCCUPIED"
    assert fake.client.calls == []

    # 本交易存在 UNKNOWN 意图 -> UNKNOWN_ORDER_PENDING
    fake.intents[2]["trade_task_id"] = 7
    fake.intents[2]["state"] = "UNKNOWN"
    order3 = fake.add_order(order_id=12)
    fake.add_intent(intent_id=4, order_id=12)
    real_execution.process_real_order(fake.conn, order3)
    assert _order_row(fake, 12)["reject_reason"] == "UNKNOWN_ORDER_PENDING"
    assert fake.client.calls == []


def test_local_guard_trade_task_shadow_or_null_rejects_route_mismatch(harness):
    for channel in ("SHADOW", None, ""):
        fake = _switch_fake(FakeDb())
        order = fake.add_order()
        fake.add_intent()
        fake.tasks[7]["execution_channel"] = channel
        real_execution.process_real_order(fake.conn, order)
        assert _order_row(fake)["reject_reason"] == "ROUTE_MISMATCH"
        assert _intent_row(fake)["state"] == "REJECTED"
        assert _intent_row(fake)["last_reason"] == "ROUTE_MISMATCH"
        assert fake.client.calls == []


def test_local_guard_trade_task_connection_replaced_rejects_route_mismatch(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.tasks[7]["execution_connection_id"] = 99
    real_execution.process_real_order(fake.conn, order)
    assert _order_row(fake)["reject_reason"] == "ROUTE_MISMATCH"
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == "ROUTE_MISMATCH"
    assert fake.client.calls == []


def test_local_guard_intent_without_trade_task_rejects_route_mismatch(harness):
    fake = harness
    order = fake.add_order(trade_task_id=None)
    fake.add_intent(trade_task_id=None)
    real_execution.process_real_order(fake.conn, order)
    assert _order_row(fake)["reject_reason"] == "ROUTE_MISMATCH"
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == "ROUTE_MISMATCH"
    assert fake.client.calls == []


def test_close_intent_allowed_when_task_disabled_but_route_matches(harness):
    fake = harness
    order = fake.add_order(side="SELL")
    fake.add_intent(position_effect="CLOSE")
    fake.tasks[7]["enabled"] = False
    fake.client.place_results.append(Accepted("ord-close", {}))
    real_execution.process_real_order(fake.conn, order)
    assert len(_place_calls(fake)) == 1
    assert _intent_row(fake)["state"] == "OPEN"
    assert _intent_row(fake)["last_reason"] is None
    assert _order_row(fake)["status"] == "SUBMITTED"


def test_local_guard_close_position_not_owned(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(position_effect="CLOSE")
    fake.position = matching.PositionState(
        D("0"), D("0"), direction="LONG", leverage=5, margin=D("0")
    )
    real_execution.process_real_order(fake.conn, order)
    assert _order_row(fake)["reject_reason"] == "POSITION_NOT_OWNED"
    assert fake.client.calls == []

    # 数量足够时平仓可通过（不受 TASK_DISABLED / D3 限制）
    fake.position = matching.PositionState(
        D("0.003"), D("100000"), direction="LONG", leverage=5, margin=D("60")
    )
    fake.tasks[7]["enabled"] = False
    fake.client.place_results.append(Accepted("ord-close", {}))
    order2 = fake.add_order(order_id=11, side="SELL")
    fake.add_intent(intent_id=2, order_id=11, position_effect="CLOSE")
    real_execution.process_real_order(fake.conn, order2)
    assert len(_place_calls(fake)) == 1


def test_local_guard_size_mismatch_and_limit_price_missing(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent(contracts=D("2"))
    real_execution.process_real_order(fake.conn, order)
    assert _order_row(fake)["reject_reason"] == "SIZE_MISMATCH"
    assert fake.client.calls == []

    fake2_intent = fake.add_intent(
        intent_id=2,
        order_id=11,
        order_type="LIMIT",
        limit_price=None,
        contracts=D("3"),
    )
    order2 = fake.add_order(order_id=11)
    real_execution.process_real_order(fake.conn, order2)
    assert _order_row(fake, 11)["reject_reason"] == "PRICE_MISSING"
    assert fake.client.calls == []


def test_submit_accepted_open_binds_venue_order_id_and_payload(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.place_results.append(
        Accepted("9001", {"code": "0", "data": {"ordId": "9001", "sCode": "0"}})
    )
    real_execution.process_real_order(fake.conn, order)
    assert len(_place_calls(fake)) == 1
    name, payload = _place_calls(fake)[0]
    assert name == "place_order"
    assert payload == {
        "instId": "BTC-USDT-SWAP",
        "tdMode": "cross",
        "side": "buy",
        "posSide": "long",
        "mrgPosition": "merge",
        "ordType": "market",
        "sz": "3",
        "clOrdId": "TP000000001000000001",
    }
    assert "reduceOnly" not in payload
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "9001"
    assert intent["send_attempts"] == 1
    assert intent["last_submitted_at"] == NOW
    row = _order_row(fake)
    assert row["status"] == "SUBMITTED"
    assert row["venue_order_id"] == "9001"
    assert row["venue"] == "DEEPCOIN"


def test_submit_limit_order_rounds_price_by_side(harness):
    fake = harness
    order = fake.add_order(order_type="LIMIT", limit_price=D("100000.15"))
    fake.add_intent(order_type="LIMIT", limit_price=D("100000.15"))
    fake.client.place_results.append(Accepted("9002", {}))
    real_execution.process_real_order(fake.conn, order)
    _, payload = _place_calls(fake)[0]
    # 开多买入向下取整，不改善价格
    assert payload["px"] == "100000.1"
    assert payload["sz"] == "3"

    # 平多加卖出向上取整
    fake2 = _switch_fake(FakeDb())
    order2 = fake2.add_order(order_id=11, side="SELL", order_type="LIMIT", limit_price=D("100010.15"))
    fake2.add_intent(
        intent_id=2,
        order_id=11,
        position_effect="CLOSE",
        order_type="LIMIT",
        limit_price=D("100010.15"),
        filled_contracts=D("0"),
    )
    fake2.client.place_results.append(Accepted("9003", {}))
    real_execution.process_real_order(fake2.conn, order2)
    _, payload2 = _place_calls(fake2)[0]
    assert payload2["side"] == "sell"
    assert payload2["posSide"] == "long"
    assert payload2["px"] == "100010.2"


def test_submit_rejected_and_unknown_persistence(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.place_results.append(Rejected("51008", "Insufficient balance", 200))
    real_execution.process_real_order(fake.conn, order)
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == "VENUE_REJECTED:51008"
    assert _order_row(fake)["status"] == "REJECTED"
    assert (
        _order_row(fake)["reject_reason"]
        == "VENUE_REJECTED:51008:Insufficient balance"
    )
    assert len(_place_calls(fake)) == 1

    fake2 = _switch_fake(FakeDb())
    order2 = fake2.add_order(order_id=11)
    fake2.add_intent(intent_id=2, order_id=11)
    fake2.client.place_results.append(Unknown("TIMEOUT"))
    real_execution.process_real_order(fake2.conn, order2)
    assert _intent_row(fake2, 2)["state"] == "UNKNOWN"
    assert _intent_row(fake2, 2)["last_reason"] == "TIMEOUT"
    assert _intent_row(fake2, 2)["venue_order_id"] is None
    assert _order_row(fake2, 11)["status"] == "SUBMITTED"
    assert len(_place_calls(fake2)) == 1
    # 再次处理同一订单：状态非 PENDING，绝不重发
    real_execution.process_real_order(fake2.conn, order2)
    assert len(_place_calls(fake2)) == 1
    assert _intent_row(fake2, 2)["state"] == "UNKNOWN"


def test_submit_venue_order_id_conflict_books_held(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.raise_unique_on_bind = True
    fake.client.place_results.append(Accepted("9001", {}))
    real_execution.process_real_order(fake.conn, order)
    assert _intent_row(fake)["state"] == "BOOKING_HELD"
    assert _intent_row(fake)["last_reason"] == "VENUE_ORDER_ID_CONFLICT"


@pytest.mark.parametrize(
    "concurrent_state,concurrent_reason,concurrent_venue",
    [
        ("MANUAL_REVIEW", "SUBMIT_UNCERTAIN_MANUAL_REVIEW", None),
        ("REJECTED", "MANUAL_REVIEW_NOT_SUBMITTED", None),
        ("OPEN", None, "pre-bound-ord"),
    ],
)
def test_venue_order_id_conflict_fallback_does_not_overwrite_concurrent_state(
    harness, concurrent_state, concurrent_reason, concurrent_venue
):
    """UniqueViolation 回滚到 fallback 之间意图被并发推进：条件 CAS 不得
    把 MANUAL_REVIEW/REJECTED/已绑定 OPEN 覆盖为 BOOKING_HELD，也不改绑订单。"""
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        created_at=NOW - timedelta(seconds=1000),
        raw_last_response={
            "unknown_reason": "TIMEOUT",
            "unknown_search_attempted": [],
            "concurrent": True,
        },
    )
    fake.raise_unique_on_bind = True

    def advance_after_unique_rollback(fake_db):
        row = fake_db.intents[1]
        row["state"] = concurrent_state
        row["last_reason"] = concurrent_reason
        row["last_detail"] = "concurrent advancement"
        row["venue_order_id"] = concurrent_venue
        row["raw_last_response"] = {"concurrent": True}
        if concurrent_state == "OPEN":
            fake_db.orders[10]["venue_order_id"] = concurrent_venue
            fake_db.orders[10]["status"] = "SUBMITTED"

    fake.concurrent_after_unique_rollback = advance_after_unique_rollback
    target = _with_identity(
        fake,
        {
            "ordId": "later-target",
            "clOrdId": _intent_row(fake)["client_order_id"],
            "state": "canceled",
            "accFillSz": "0",
        },
    )
    fake.client.list_history_results.append(ReadResult([target]))
    real_execution._reset_reconcile_rotation()
    real_execution.reconcile_real_intents(fake.conn, now=NOW)

    intent = _intent_row(fake)
    assert intent["state"] == concurrent_state
    assert intent["last_reason"] == concurrent_reason
    assert intent["last_detail"] == "concurrent advancement"
    assert intent["venue_order_id"] == concurrent_venue
    assert "conflict" not in (intent["raw_last_response"] or {})
    order = _order_row(fake)
    assert order["venue_order_id"] == concurrent_venue
    assert order["status"] == "SUBMITTED"
    assert _place_calls(fake) == []


def test_submit_intent_missing_rejects_zero_write(harness):
    fake = harness
    order = fake.add_order(order_id=99)
    real_execution.process_real_order(fake.conn, order)
    assert fake.client.calls == []
    assert _order_row(fake, 99)["status"] == "REJECTED"
    assert _order_row(fake, 99)["reject_reason"] == "INTENT_MISSING"


def test_submit_price_missing_and_unmapped_instrument(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(
        order_type="LIMIT", limit_price=None, spec_json=dict(SPEC)
    )
    real_execution.process_real_order(fake.conn, order)
    assert _order_row(fake)["reject_reason"] == "PRICE_MISSING"

    fake2 = _switch_fake(FakeDb())
    order2 = fake2.add_order(order_id=11)
    fake2.add_intent(
        intent_id=2,
        order_id=11,
        market_instrument_id="BINANCE:SWAP:SOL-USDT",
        inst_id="SOL-USDT-SWAP",
    )
    real_execution.process_real_order(fake2.conn, order2)
    assert _order_row(fake2, 11)["reject_reason"] == "INSTRUMENT_NOT_MAPPED"


# ---------------------------------------------------------------------------
# 对账与恢复
# ---------------------------------------------------------------------------


def test_sending_older_than_60s_becomes_unknown_and_never_resends(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="SENDING",
        last_submitted_at=NOW - timedelta(seconds=61),
        send_attempts=1,
    )
    updated = real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert updated == 1
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["last_reason"] == "SENDING_TIMEOUT"
    assert fake.client.calls == []  # 本轮只做崩溃窗口收敛
    # 下一轮走只读恢复；仍绝不重发下单
    fake.client.list_pending_results.append(ReadResult([]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert all(call[0] != "place_order" for call in fake.client.calls)


def test_sending_younger_than_60s_stays_sending(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="SENDING",
        last_submitted_at=NOW - timedelta(seconds=10),
        send_attempts=1,
    )
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 0
    assert _intent_row(fake)["state"] == "SENDING"
    assert fake.client.calls == []


def test_unknown_recovers_via_pending_and_binds_ord_id(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    fake.client.list_pending_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "live",
                        "accFillSz": "0",
                    },
                )
            ]
        )
    )
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "55"
    assert _order_row(fake)["venue_order_id"] == "55"
    assert [call[0] for call in fake.client.calls] == ["list_pending"]


def test_unknown_recovers_via_fills_books_and_fills(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={
            "unknown_reason": "TIMEOUT",
            "unknown_search_attempted": ["list_pending"],
        },
    )
    fill = _with_identity(
        fake,
        {
            "tradeId": "t1",
            "ordId": "56",
            "fillPx": "100000",
            "fillSz": "3",
            "feeCcy": "USDT",
            "fee": "0.09",
            "side": "buy",
            "posSide": "long",
        },
    )
    fake.client.list_fills_results.append(ReadResult([fill]))
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    intent = _intent_row(fake)
    assert intent["state"] == "FILLED"
    assert intent["venue_order_id"] == "56"
    assert intent["filled_contracts"] == D("3")
    assert len(fake.fills) == 1
    assert _order_row(fake)["status"] == "FILLED"
    calls = fake.client.calls
    assert [call[0] for call in calls] == ["list_pending", "list_fills"]
    # 重放同一成交推送：去重不重复入账
    fake.client.list_fills_results.append(ReadResult([fill]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert len(fake.fills) == 1
    assert _intent_row(fake)["filled_contracts"] == D("3")


def test_unknown_three_misses_keeps_unknown_and_retries_with_backoff(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "DISCONNECT", "unknown_search_attempted": []},
    )
    fake.client.list_pending_results.extend([ReadResult([]), ReadResult([])])
    fake.client.list_fills_results.extend([ReadResult([]), ReadResult([])])
    fake.client.list_history_results.extend([ReadResult([]), ReadResult([])])
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    raw = intent["raw_last_response"]
    assert raw["unknown_search_attempted"] == [
        "list_pending",
        "list_fills",
        "list_history",
    ]
    assert raw["unknown_attempts"] == 1
    assert raw["unknown_next_retry_at"] == "2026-12-20T12:00:05.000Z"
    assert [call[0] for call in fake.client.calls] == [
        "list_pending",
        "list_fills",
        "list_history",
    ]
    # 未到下次退避时间：不再请求，也不伪造终态
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert len(fake.client.calls) == 3
    assert _intent_row(fake)["state"] == "UNKNOWN"
    # 到达 5 秒退避后重新查询全部三阶段；全部为空仍保持 UNKNOWN 并继续退避
    real_execution.reconcile_real_intents(fake.conn, now=NOW + timedelta(seconds=5))
    assert [call[0] for call in fake.client.calls] == [
        "list_pending",
        "list_fills",
        "list_history",
        "list_pending",
        "list_fills",
        "list_history",
    ]
    intent2 = _intent_row(fake)
    assert intent2["state"] == "UNKNOWN"
    assert intent2["raw_last_response"]["unknown_attempts"] == 2
    assert intent2["raw_last_response"]["unknown_next_retry_at"] == (
        "2026-12-20T12:00:20.000Z"
    )
    assert all(call[0] != "place_order" for call in fake.client.calls)


def test_unknown_read_failure_does_not_change_state_or_mark_attempt(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    fake.client.list_pending_results.append(ReadFailed("TIMEOUT"))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["raw_last_response"]["unknown_search_attempted"] == []
    # 第 22 轮：读失败按退避阶梯（5s）安排下一次尝试，并持久化失败次数与游标。
    raw = intent["raw_last_response"]
    assert raw["unknown_scan"]["read_failures"] == 1
    assert raw["unknown_scan"]["stage"] == "pending"
    assert raw["unknown_next_retry_at"] == "2026-12-20T12:00:05.000Z"
    # 未到退避时间不重试
    real_execution.reconcile_real_intents(fake.conn, now=NOW + timedelta(seconds=4))
    assert len(fake.client.calls) == 1
    assert _intent_row(fake)["state"] == "UNKNOWN"
    # 退避到期后从同一页重试并成功恢复
    fake.client.list_pending_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "57",
                        "state": "live",
                        "accFillSz": "0",
                    },
                )
            ]
        )
    )
    real_execution.reconcile_real_intents(fake.conn, now=NOW + timedelta(seconds=5))
    assert _intent_row(fake)["state"] == "OPEN"
    assert _intent_row(fake)["venue_order_id"] == "57"


def test_unknown_history_canceled_recovery(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={
            "unknown_reason": "TIMEOUT",
            "unknown_search_attempted": ["list_pending", "list_fills"],
        },
    )
    fake.client.list_history_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "66",
                        "state": "canceled",
                        "accFillSz": "0",
                    },
                )
            ]
        )
    )
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "CANCELED"
    assert _order_row(fake)["status"] == "CANCELLED"
    assert fake.fills == []


def test_bound_order_partial_then_filled_and_duplicate_fill_dedup(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="OPEN", venue_order_id="55")
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "partially_filled",
                        "accFillSz": "1",
                    },
                )
            ]
        )
    )
    fill1 = _with_identity(
        fake,
        {
            "tradeId": "t1",
            "ordId": "55",
            "fillPx": "100000",
            "fillSz": "1",
            "feeCcy": "USDT",
            "fee": "0.03",
            "side": "buy",
            "posSide": "long",
        },
    )
    fake.client.list_fills_results.append(ReadResult([fill1]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "PARTIAL"
    assert _intent_row(fake)["filled_contracts"] == D("1")
    assert _order_row(fake)["status"] == "SUBMITTED"
    expected_begin = int((NOW - timedelta(seconds=5)).timestamp() * 1000)
    assert fake.client.calls[-1][0] == "list_fills"
    assert fake.client.calls[-1][3] == expected_begin

    fill2 = dict(
        fill1, tradeId="t2", fillSz="2", fillPx="110000", fee="0.066"
    )
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "filled",
                        "accFillSz": "3",
                    },
                )
            ]
        )
    )
    # 同一轮 list_fills 同时返回旧成交（重复）与新成交
    fake.client.list_fills_results.append(ReadResult([fill1, fill2]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "FILLED"
    assert intent["filled_contracts"] == D("3")
    assert len(fake.fills) == 2
    assert _order_row(fake)["status"] == "FILLED"


def test_unrecognized_state_keeps_state_and_does_not_book(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="OPEN", venue_order_id="55")
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "paused_new_state",
                        "accFillSz": "1",
                    },
                )
            ]
        )
    )
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["last_reason"] == "UNRECOGNIZED_STATE"
    assert [call[0] for call in fake.client.calls] == ["get_order"]
    assert fake.fills == []


def test_read_failure_does_not_change_bound_intent_state(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="OPEN", venue_order_id="55")
    fake.client.get_order_results.append(ReadFailed("TIMEOUT"))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["last_reason"] is None
    assert [call[0] for call in fake.client.calls] == ["get_order"]


def test_cancel_pending_sends_once_and_waits_for_query_confirmation(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="CANCEL_PENDING", venue_order_id="55")
    fake.client.cancel_results.append(Accepted("55", {}))
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "live",
                        "accFillSz": "0",
                    },
                )
            ]
        )
    )
    fake.client.list_fills_results.append(ReadResult([]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "CANCEL_SENDING"
    cancel_calls = [c for c in fake.client.calls if c[0] == "cancel_order"]
    assert len(cancel_calls) == 1

    # 第二轮仍在 CANCEL_SENDING：只查询，不重发撤单
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "CANCEL_SENDING"
    cancel_calls = [c for c in fake.client.calls if c[0] == "cancel_order"]
    assert len(cancel_calls) == 1

    # 查询确认取消
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "canceled",
                        "accFillSz": "0",
                    },
                )
            ]
        )
    )
    fake.client.list_fills_results.append(ReadResult([]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "CANCELED"
    assert _order_row(fake)["status"] == "CANCELLED"
    assert len([c for c in fake.client.calls if c[0] == "cancel_order"]) == 1


def test_cancel_pending_timeout_keeps_cancel_sending_and_never_resends(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="CANCEL_PENDING", venue_order_id="55")
    fake.client.cancel_results.append(Unknown("TIMEOUT"))
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "live",
                        "accFillSz": "0",
                    },
                )
            ]
        )
    )
    fake.client.list_fills_results.append(ReadResult([]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "CANCEL_SENDING"
    assert _intent_row(fake)["last_reason"] == "CANCEL_SEND_UNKNOWN"
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "CANCEL_SENDING"
    assert len([c for c in fake.client.calls if c[0] == "cancel_order"]) == 1


def test_cancel_pending_rejected_returns_to_query_state(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="CANCEL_PENDING", venue_order_id="55", filled_contracts=D("1")
    )
    fake.client.cancel_results.append(Rejected("51400", "Order cannot be canceled", 200))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "PARTIAL"
    assert intent["last_reason"] == "CANCEL_REJECTED:51400"
    assert len([c for c in fake.client.calls if c[0] == "cancel_order"]) == 1


def test_cancel_pending_switch_off_keeps_state_zero_write(harness, monkeypatch):
    fake = harness
    fake.add_order()
    fake.add_intent(state="CANCEL_PENDING", venue_order_id="55")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "false")
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "CANCEL_PENDING"
    assert intent["last_reason"] == "DEEPCOIN_SUBMIT_DISABLED"
    assert fake.client.calls == []


def test_cancel_cas_failure_does_not_send(harness, monkeypatch):
    fake = harness
    fake.add_order()
    fake.add_intent(state="CANCEL_PENDING", venue_order_id="55")
    monkeypatch.setattr(
        real_execution.db, "mark_intent_cancel_sending", lambda conn, iid: False
    )
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert fake.client.calls == []
    assert _intent_row(fake)["state"] == "CANCEL_PENDING"


def test_partial_fill_then_cancel_preserves_filled_part(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="CANCEL_SENDING", venue_order_id="55")
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "canceled",
                        "accFillSz": "1",
                    },
                )
            ]
        )
    )
    partial_fill = _with_identity(
        fake,
        {
            "tradeId": "t1",
            "ordId": "55",
            "fillPx": "100000",
            "fillSz": "1",
            "feeCcy": "USDT",
            "fee": "0.03",
            "side": "buy",
            "posSide": "long",
        },
    )
    fake.client.list_fills_results.append(ReadResult([partial_fill]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "CANCELED"
    assert intent["filled_contracts"] == D("1")
    assert len(fake.fills) == 1
    assert _order_row(fake)["status"] == "CANCELLED"


def test_booking_held_intent_is_skipped_without_requests(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="BOOKING_HELD", venue_order_id="55")
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 0
    assert fake.client.calls == []
    assert _intent_row(fake)["state"] == "BOOKING_HELD"


def test_terminal_recent_intent_still_books_unbooked_fill(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="FILLED", venue_order_id="55")
    fill = _with_identity(
        fake,
        {
            "tradeId": "t-late",
            "ordId": "55",
            "fillPx": "100000",
            "fillSz": "1",
            "feeCcy": "USDT",
            "fee": "0.03",
            "side": "buy",
            "posSide": "long",
        },
    )
    fake.client.list_fills_results.append(ReadResult([fill]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert len(fake.fills) == 1
    assert _intent_row(fake)["state"] == "FILLED"
    assert [call[0] for call in fake.client.calls] == ["list_fills"]
    assert fake.client.calls[0][3] == int(
        (NOW - timedelta(seconds=5)).timestamp() * 1000
    )


# ---------------------------------------------------------------------------
# 第 21 轮：授权校验、发单前原子门禁、身份核验、分页/退避恢复
# ---------------------------------------------------------------------------


def _assert_rejected_zero_place(fake, order, expected_reason=None):
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _order_row(fake)["status"] == "REJECTED"
    if expected_reason is not None:
        assert _intent_row(fake)["last_reason"] == expected_reason
        assert _order_row(fake)["reject_reason"] == expected_reason


def test_process_real_order_requires_authorization(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setattr(
        real_execution.admission_api,
        "evaluate_order",
        lambda oid: AdmissionVerdict(True, [{"code": "OK", "passed": True}], None, None),
    )
    _assert_rejected_zero_place(fake, order, "ADMISSION_PERMIT_MISSING")
    assert fake.client.calls == []


def test_permit_missing_on_intent_rejected_zero_write(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(admission_token=None)
    _assert_rejected_zero_place(fake, order, "ADMISSION_PERMIT_MISSING")
    assert fake.client.calls == []


def test_permit_expired_rejected_zero_write(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(admission_expires_at=REAL_NOW - timedelta(seconds=1))
    _assert_rejected_zero_place(fake, order, "ADMISSION_PERMIT_EXPIRED")
    assert fake.client.calls == []


def test_permit_revoked_rejected_zero_write(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(
        admission_revoked_at=REAL_NOW,
        admission_revoked_reason="TASK_DISABLED",
    )
    _assert_rejected_zero_place(fake, order, "ADMISSION_PERMIT_REVOKED")
    assert fake.client.calls == []


def test_permit_consumed_rejected_zero_write(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(admission_consumed_at=REAL_NOW)
    _assert_rejected_zero_place(fake, order, "ADMISSION_PERMIT_CONSUMED")
    assert fake.client.calls == []


def test_permit_token_mismatch_rejected_zero_write(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(admission_token="B" * 32)
    _assert_rejected_zero_place(fake, order, "ADMISSION_PERMIT_INVALID")
    assert fake.client.calls == []


def test_gate_exchange_balance_changed_rejected_zero_place(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    # 权益相对快照下跌 1%（超过 0.5% 容差）-> 拒绝。
    fake.client.balances = [
        {"ccy": "USDT", "equity": "99000", "availBal": "100000"}
    ]
    _assert_rejected_zero_place(fake, order, "EXCHANGE_STATE_CHANGED")
    assert _place_calls(fake) == []


def test_gate_exchange_equity_increase_passes(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.balances = [
        {"ccy": "USDT", "equity": "100100", "availBal": "100000"}
    ]
    fake.client.place_results.append(Accepted("9001", {}))
    real_execution.process_real_order(fake.conn, order)
    assert len(_place_calls(fake)) == 1
    assert _intent_row(fake)["state"] == "OPEN"


def test_gate_exchange_equity_drop_within_tolerance_passes(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    # 下跌 0.3% < 0.5% 容差 -> 放行；精确边界 0.5% 也放行。
    for equity in ("99700", "99500"):
        fake2 = _switch_fake(FakeDb())
        order2 = fake2.add_order()
        fake2.add_intent()
        fake2.client.balances = [
            {"ccy": "USDT", "equity": equity, "availBal": "100000"}
        ]
        fake2.client.place_results.append(Accepted("9002", {}))
        real_execution.process_real_order(fake2.conn, order2)
        assert len(_place_calls(fake2)) == 1
        assert _intent_row(fake2)["state"] == "OPEN"


def test_gate_exchange_nonpositive_equity_unavailable_zero_place(harness):
    fake = harness
    for equity in ("0", "-1"):
        fake2 = _switch_fake(FakeDb())
        order = fake2.add_order()
        fake2.add_intent()
        fake2.client.balances = [
            {"ccy": "USDT", "equity": equity, "availBal": "100000"}
        ]
        _assert_rejected_zero_place(fake2, order, "EXCHANGE_STATE_UNAVAILABLE")
        assert _place_calls(fake2) == []


def test_gate_exchange_negative_available_unavailable_zero_place(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.balances = [
        {"ccy": "USDT", "equity": "100000", "availBal": "-1"}
    ]
    _assert_rejected_zero_place(fake, order, "EXCHANGE_STATE_UNAVAILABLE")
    assert _place_calls(fake) == []


def test_gate_exchange_available_below_est_margin_rejected_zero_place(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(est_margin=D("60"))
    fake.client.balances = [
        {"ccy": "USDT", "equity": "100000", "availBal": "59"}
    ]
    _assert_rejected_zero_place(fake, order, "EXCHANGE_STATE_CHANGED")
    assert _place_calls(fake) == []


def test_gate_exchange_available_drop_but_above_est_margin_passes(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(est_margin=D("60"))
    # 可用大幅低于快照但仍 >= 本意图 est_margin -> 放行。
    fake.client.balances = [
        {"ccy": "USDT", "equity": "100000", "availBal": "60"}
    ]
    fake.client.place_results.append(Accepted("9003", {}))
    real_execution.process_real_order(fake.conn, order)
    assert len(_place_calls(fake)) == 1
    assert _intent_row(fake)["state"] == "OPEN"


def test_gate_exchange_available_fallback_when_est_margin_missing_or_zero(harness):
    for est_margin in (None, D("0")):
        fake = _switch_fake(FakeDb())
        order = fake.add_order()
        fake.add_intent(est_margin=est_margin)
        fake.client.balances = [
            {"ccy": "USDT", "equity": "100000", "availBal": "99700"}
        ]
        fake.client.place_results.append(Accepted("9004", {}))
        real_execution.process_real_order(fake.conn, order)
        assert len(_place_calls(fake)) == 1
        assert _intent_row(fake)["state"] == "OPEN"

        fake2 = _switch_fake(FakeDb())
        order2 = fake2.add_order()
        fake2.add_intent(est_margin=est_margin)
        fake2.client.balances = [
            {"ccy": "USDT", "equity": "100000", "availBal": "99000"}
        ]
        _assert_rejected_zero_place(fake2, order2, "EXCHANGE_STATE_CHANGED")
        assert _place_calls(fake2) == []


def test_gate_exchange_positions_changed_rejected_zero_place(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.positions = [
        {"instId": "BTC-USDT-SWAP", "posSide": "long", "pos": "3"}
    ]
    _assert_rejected_zero_place(fake, order, "EXCHANGE_STATE_CHANGED")
    assert _place_calls(fake) == []


def test_gate_exchange_read_failure_rejected_zero_place(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    fake.client.get_balances_results.append(ReadFailed("TIMEOUT"))
    _assert_rejected_zero_place(fake, order, "EXCHANGE_STATE_UNAVAILABLE")
    assert _place_calls(fake) == []


@pytest.mark.parametrize("terminal_state", ["CANCELED", "FILLED"])
def test_late_accepted_never_overwrites_terminal_or_binds(
    harness, monkeypatch, terminal_state
):
    fake = harness
    order = fake.add_order()
    fake.add_intent()

    def place_and_terminal(payload):
        fake.intents[1]["state"] = terminal_state
        fake.orders[10]["status"] = (
            "CANCELLED" if terminal_state == "CANCELED" else "FILLED"
        )
        return Accepted("9001", {"ordId": "9001"})

    monkeypatch.setattr(fake.client, "place_order", place_and_terminal)
    real_execution.process_real_order(fake.conn, order)
    assert _intent_row(fake)["state"] == terminal_state
    assert _intent_row(fake)["venue_order_id"] is None
    assert _order_row(fake)["venue_order_id"] is None
    assert _order_row(fake)["status"] == (
        "CANCELLED" if terminal_state == "CANCELED" else "FILLED"
    )


@pytest.mark.parametrize(
    "result",
    [
        Rejected("51008", "Insufficient balance", 200),
        Unknown("TIMEOUT"),
    ],
)
def test_late_rejected_or_unknown_does_not_overwrite_cancel_pending(
    harness, monkeypatch, result
):
    fake = harness
    order = fake.add_order()
    fake.add_intent()

    def place_and_cancel(payload):
        fake.intents[1]["state"] = "CANCEL_PENDING"
        fake.intents[1]["last_reason"] = "TASK_DISABLED"
        fake.orders[10]["status"] = "CANCELLED"
        return result

    monkeypatch.setattr(fake.client, "place_order", place_and_cancel)
    real_execution.process_real_order(fake.conn, order)
    intent = _intent_row(fake)
    assert intent["state"] == "CANCEL_PENDING"
    assert intent["last_reason"] == "TASK_DISABLED"
    assert intent["venue_order_id"] is None
    assert _order_row(fake)["status"] == "CANCELLED"


def test_unknown_order_row_identity_mismatch_not_bound(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    fake.client.list_pending_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {"ordId": "55", "state": "live", "accFillSz": "0"},
                    instId="ETH-USDT-SWAP",
                )
            ]
        )
    )
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    assert intent["last_reason"] == "IDENTITY_MISMATCH"
    assert _order_row(fake)["venue_order_id"] is None


def test_unknown_fill_identity_mismatch_not_bound_or_booked(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    bad_fill = _with_identity(
        fake,
        {
            "tradeId": "t1",
            "ordId": "56",
            "fillPx": "100000",
            "fillSz": "3",
            "feeCcy": "USDT",
            "fee": "0.09",
            "side": "sell",
            "posSide": "long",
        },
    )
    fake.client.list_fills_results.append(ReadResult([bad_fill]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    assert intent["last_reason"] == "IDENTITY_MISMATCH"
    assert fake.fills == []
    assert _order_row(fake)["venue_order_id"] is None


def test_bound_order_identity_mismatch_does_not_transition_or_book(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="OPEN", venue_order_id="55")
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "filled",
                        "accFillSz": "3",
                    },
                    sz="4",
                )
            ]
        )
    )
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["last_reason"] == "IDENTITY_MISMATCH"
    assert fake.fills == []
    assert [call[0] for call in fake.client.calls] == ["get_order"]


def test_bound_fill_identity_mismatch_does_not_book(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="OPEN", venue_order_id="55")
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "55",
                        "state": "filled",
                        "accFillSz": "3",
                    },
                )
            ]
        )
    )
    bad_fill = _with_identity(
        fake,
        {
            "tradeId": "t1",
            "ordId": "55",
            "fillPx": "100000",
            "fillSz": "3",
            "feeCcy": "USDT",
            "fee": "0.09",
            "side": "buy",
            "posSide": "long",
        },
        instId="ETH-USDT-SWAP",
    )
    fake.client.list_fills_results.append(ReadResult([bad_fill]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] != "FILLED"
    assert intent["last_reason"] == "IDENTITY_MISMATCH"
    assert fake.fills == []


def test_filled_late_fill_books_dedupes_and_never_resends(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="FILLED", venue_order_id="55", filled_contracts=D("2"))
    fill = _with_identity(
        fake,
        {
            "tradeId": "t-late",
            "ordId": "55",
            "fillPx": "100000",
            "fillSz": "1",
            "feeCcy": "USDT",
            "fee": "0.03",
            "side": "buy",
            "posSide": "long",
        },
    )
    fake.client.list_fills_results.append(ReadResult([fill]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "FILLED"
    assert _intent_row(fake)["filled_contracts"] == D("3")
    assert len(fake.fills) == 1
    # 重复推送同一成交：去重，不重复入账，不重发
    fake.client.list_fills_results.append(ReadResult([fill]))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "FILLED"
    assert len(fake.fills) == 1
    assert all(call[0] != "place_order" for call in fake.client.calls)


def test_unknown_recovers_with_over_100_fills_and_books_all(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        contracts=D("150"),
        planned_base_qty=D("0.150"),
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    fills = [
        _with_identity(
            fake,
            {
                "tradeId": f"t{i}",
                "ordId": "77",
                "fillPx": "100000",
                "fillSz": "1",
                "feeCcy": "USDT",
                "fee": "0.01",
                "side": "buy",
                "posSide": "long",
            },
        )
        for i in range(1, 151)
    ]
    fake.client.list_fills_results.append(ReadResult(fills))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "FILLED"
    assert intent["venue_order_id"] == "77"
    assert intent["filled_contracts"] == D("150")
    assert len(fake.fills) == 150
    assert all(call[0] != "place_order" for call in fake.client.calls)


def test_unknown_pending_over_100_finds_target(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    rows = [
        {"ordId": str(i), "clOrdId": f"OTHER{i}", "state": "live"}
        for i in range(1, 101)
    ]
    rows.append(
        _with_identity(
            fake, {"ordId": "88", "state": "live", "accFillSz": "0"}
        )
    )
    fake.client.list_pending_results.append(ReadResult(rows))
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "88"
    assert [call[0] for call in fake.client.calls] == ["list_pending"]


def test_unknown_empty_first_round_recovers_in_later_round(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "DISCONNECT", "unknown_search_attempted": []},
    )
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    assert _intent_row(fake)["state"] == "UNKNOWN"
    assert _intent_row(fake)["raw_last_response"]["unknown_attempts"] == 1
    fake.client.list_pending_results.append(
        ReadResult(
            [_with_identity(fake, {"ordId": "89", "state": "live", "accFillSz": "0"})]
        )
    )
    # 未到退避时间不查询
    real_execution.reconcile_real_intents(fake.conn, now=NOW + timedelta(seconds=2))
    assert _intent_row(fake)["state"] == "UNKNOWN"
    assert len(fake.client.calls) == 3
    # 到 5 秒退避后下一轮查询并恢复
    real_execution.reconcile_real_intents(fake.conn, now=NOW + timedelta(seconds=5))
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "89"
    assert [call[0] for call in fake.client.calls][-1] == "list_pending"


# ---------------------------------------------------------------------------
# 第 22 轮：F-32 原子拒绝/本地收敛与 F-33 可续扫/退避/轮转
# ---------------------------------------------------------------------------


def test_entry_sending_order_new_converges_rejected_zero_place(harness):
    """意图 SENDING 已消费但订单仍 NEW（迟到提交从未发送）：本地收敛
    REJECTED/REJECTED，0 POST，不映射为 SUBMITTED 留给对账或进入 UNKNOWN。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent(state="PENDING")
    intent = _intent_row(fake)
    intent["state"] = "SENDING"
    intent["admission_consumed_at"] = NOW
    intent["send_attempts"] = 1
    intent["last_submitted_at"] = NOW
    order["status"] = "NEW"

    real_execution.process_real_order(fake.conn, order)

    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "REJECTED"
    assert _order_row(fake)["reject_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert _intent_row(fake)["venue_order_id"] is None
    assert _intent_row(fake)["state"] != "UNKNOWN"


def test_permit_expired_after_consume_converges_rejected_zero_place(harness):
    """consume 返回 allowed 后、发送前许可过期：不发送，本地收敛为
    REJECTED/REJECTED，原因 ADMISSION_PERMIT_EXPIRED。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent()

    def consume_then_expire(f, order_id, token):
        result = f._consume_cas(order_id, token)
        assert result.allowed
        f.intents[1]["admission_expires_at"] = REAL_NOW - timedelta(seconds=1)
        return result

    fake.consume_effect = consume_then_expire
    real_execution.process_real_order(fake.conn, order)

    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "REJECTED"
    assert _order_row(fake)["reject_reason"] == "ADMISSION_PERMIT_EXPIRED"
    intent = _intent_row(fake)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "ADMISSION_PERMIT_EXPIRED"
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert intent["venue_order_id"] is None
    assert intent["state"] != "UNKNOWN"


def test_admission_issue_busy_rolls_back_keeps_new_pending_zero_place(
    harness, monkeypatch
):
    """准入返回 ADMISSION_ISSUE_BUSY：可重试，回滚认领，不拒绝、不消耗、不外写。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setattr(
        real_execution.admission_api,
        "evaluate_order",
        lambda oid: AdmissionVerdict(
            False,
            [
                {
                    "code": admission_api.ISSUE_BUSY,
                    "passed": False,
                    "messageZh": "签发阶段行锁冲突",
                }
            ],
            None,
        ),
    )
    real_execution.process_real_order(fake.conn, order)

    assert fake.client.calls == []
    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "NEW"
    assert _order_row(fake)["reject_reason"] is None
    intent = _intent_row(fake)
    assert intent["state"] == "PENDING"
    assert intent["last_reason"] is None
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    assert fake.consume_calls == []
    assert fake.conn.rollbacks == 1
    assert fake.conn.commits == 0


def test_consume_unavailable_atomic_reject_miss_converges_or_rolls_back(harness):
    """consume UNAVAILABLE 且原子拒绝 CAS 0 行：若意图已是他人/已消费的
    SENDING 但令牌不匹配 → 回滚不写订单；下一轮认领再按 SENDING+NEW 收敛。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent()

    # consume 进行中 Java 已提交 SENDING/消费（但令牌不是本次准入令牌）。
    def other_consume_races(f, order_id, token):
        f.intents[1]["state"] = "SENDING"
        f.intents[1]["admission_consumed_at"] = NOW
        f.intents[1]["admission_token"] = "B" * 32
        return ConsumeVerdict(False, "ADMISSION_CONSUME_UNAVAILABLE", "timeout")

    fake.consume_effect = other_consume_races

    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    # 本轮不把订单写成 REJECTED（CAS 0 行，令牌不匹配）。
    assert _order_row(fake)["status"] == "NEW"
    assert _order_row(fake)["reject_reason"] is None
    assert _intent_row(fake)["state"] == "SENDING"
    assert fake.conn.rollbacks >= 1

    # 下一轮认领：入口发现 SENDING+NEW，本地收敛为 REJECTED/REJECTED、0 POST。
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert _order_row(fake)["status"] == "REJECTED"
    assert _order_row(fake)["reject_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert _intent_row(fake)["state"] == "REJECTED"
    assert _intent_row(fake)["last_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert _intent_row(fake)["state"] != "UNKNOWN"


def test_reconcile_time_budget_zero_processes_one_intent_per_round_and_rotates(
    harness, monkeypatch
):
    """时间预算极小（参数传 0）：每轮只开始处理 1 个意图；游标停在本轮
    实际处理过的最后一个意图，3 个意图按轮次依次推进，不丢不跳。"""
    fake = harness
    for idx in range(3):
        order_id = 20 + idx
        intent_id = 10 + idx
        fake.add_order(order_id=order_id)
        fake.add_intent(
            intent_id=intent_id,
            order_id=order_id,
            client_order_id=f"TP{idx:018d}"[:20],
            state="UNKNOWN",
            raw_last_response={
                "unknown_reason": "TIMEOUT",
                "unknown_search_attempted": [],
            },
        )
    processed: list[int] = []
    original_one = real_execution._reconcile_one

    def spy_one(conn, brief, *, now=None, http_client=None):
        processed.append(int(brief["id"]))
        return original_one(conn, brief, now=now, http_client=http_client)

    monkeypatch.setattr(real_execution, "_reconcile_one", spy_one)
    real_execution._reset_reconcile_rotation()
    try:
        for expected_id in (10, 11, 12, 10):
            before = len(processed)
            real_execution.reconcile_real_intents(
                fake.conn, now=NOW, time_budget_sec=0
            )
            assert processed[before:] == [expected_id]
            assert real_execution._reconcile_cursor_id == expected_id
        # 前 3 轮各完成一个意图的扫描（attempts=1），均未被跳过或重复。
        assert {iid: _intent_row(fake, iid)["raw_last_response"]["unknown_attempts"]
                for iid in (10, 11, 12)} == {10: 1, 11: 1, 12: 1}
    finally:
        real_execution._reset_reconcile_rotation()


def test_reconcile_time_budget_env_defaults_and_param_parsing(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC", raising=False)
    assert real_execution._reconcile_time_budget(None) == 10.0
    monkeypatch.setenv("TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC", "2.5")
    assert real_execution._reconcile_time_budget(None) == 2.5
    for bad in ("", "abc", "0", "-1", "nan", "inf"):
        monkeypatch.setenv("TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC", bad)
        assert real_execution._reconcile_time_budget(None) == 10.0
    # 测试参数：0 表示极小预算；非法/负数回退默认。
    assert real_execution._reconcile_time_budget(0) == 0.0
    assert real_execution._reconcile_time_budget(3) == 3.0
    assert real_execution._reconcile_time_budget("bad") == 10.0
    assert real_execution._reconcile_time_budget(-1) == 10.0
    assert real_execution._reconcile_time_budget(float("inf")) == 10.0


def test_unknown_scan_budget_resumes_pending_page_without_rescan(
    harness, monkeypatch
):
    """预算耗尽保存 burst 游标：下一轮从 pending 页码继续，不从头重扫。"""
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    rows_page = [
        {"ordId": str(i), "clOrdId": f"OTHER{i}", "state": "live"}
        for i in range(deepcoin.PAGE_LIMIT)
    ]
    fake.client.list_pending_results.extend(
        [
            ReadResult(rows_page),
            ReadResult(rows_page),
            ReadResult(
                [
                    _with_identity(
                        fake, {"ordId": "90", "state": "live", "accFillSz": "0"}
                    )
                ]
            ),
        ]
    )
    monkeypatch.setenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", "2")
    real_execution._reset_reconcile_rotation()

    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    raw = intent["raw_last_response"]
    assert raw["unknown_scan"]["stage"] == "pending"
    assert raw["unknown_scan"]["pending_index"] == 3
    assert "unknown_next_retry_at" not in raw
    assert [(c[0], c[2]) for c in fake.client.calls] == [
        ("list_pending", 1),
        ("list_pending", 2),
    ]

    # 同一时间立即续扫（不额外退避），从 index=3 继续并命中恢复。
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "90"
    assert [(c[0], c[2]) for c in fake.client.calls] == [
        ("list_pending", 1),
        ("list_pending", 2),
        ("list_pending", 3),
    ]
    assert all(call[0] != "list_fills" for call in fake.client.calls)


def test_unknown_read_failure_backoff_ladder_bounded_in_one_hour(harness):
    """持续 ReadFailed：退避阶梯 5→15→60→300→900→3600 生效；模拟 1 小时内
    仅发出 6 次页请求（对比旧行为每 5 秒一次 ≈ 720 次）；成功一页后计数清零。"""
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    fake.client.list_pending_results.extend([ReadFailed("TIMEOUT")] * 10)
    real_execution._reset_reconcile_rotation()

    # 到期窗口先后落在 NOW、+5、+20、+80、+380、+1280 秒，共 6 次请求；
    # 第 6 次失败后下次退避到 +4880 秒（超出 1 小时窗口）。
    attempt_offsets = [0, 5, 20, 80, 380, 1280]
    for expected_count, offset in enumerate(attempt_offsets, start=1):
        real_execution.reconcile_real_intents(
            fake.conn, now=NOW + timedelta(seconds=offset)
        )
        assert len(fake.client.calls) == expected_count
    intent = _intent_row(fake)
    raw = intent["raw_last_response"]
    assert raw["unknown_next_retry_at"] == "2026-12-20T13:21:20.000Z"
    assert raw["unknown_scan"]["read_failures"] == 6
    assert raw["unknown_scan"]["last_read_failure"] == "TIMEOUT"
    assert raw["unknown_search_attempted"] == []
    # 主循环每 5 秒轮询一次，未到 1 小时人工处置期限前不再请求：总计仅 6 次。
    # （created_at 为 NOW-5s；+3590s 时距 created_at 3595s < 3600s 默认期限。）
    for second in range(1300, 3590, 5):
        real_execution.reconcile_real_intents(
            fake.conn, now=NOW + timedelta(seconds=second)
        )
    assert len(fake.client.calls) == 6
    assert _intent_row(fake)["state"] == "UNKNOWN"

    # 成功一页后失败计数清零：下一页再失败重新从 5 秒起算。
    fake2 = _switch_fake(FakeDb())
    fake2.add_order()
    fake2.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    fake2.client.list_pending_results.extend(
        [ReadFailed("TIMEOUT"), ReadFailed("TIMEOUT"), ReadResult([])]
    )
    fake2.client.list_fills_results.append(ReadFailed("TIMEOUT"))
    real_execution._reset_reconcile_rotation()
    real_execution.reconcile_real_intents(fake2.conn, now=NOW)
    real_execution.reconcile_real_intents(
        fake2.conn, now=NOW + timedelta(seconds=5)
    )
    raw2 = _intent_row(fake2)["raw_last_response"]
    assert raw2["unknown_scan"]["read_failures"] == 2
    assert raw2["unknown_next_retry_at"] == "2026-12-20T12:00:20.000Z"
    real_execution.reconcile_real_intents(
        fake2.conn, now=NOW + timedelta(seconds=20)
    )
    raw2 = _intent_row(fake2)["raw_last_response"]
    assert raw2["unknown_scan"]["stage"] == "fills"
    assert raw2["unknown_scan"]["read_failures"] == 1
    assert raw2["unknown_scan"]["last_read_failure"] == "TIMEOUT"
    assert raw2["unknown_next_retry_at"] == "2026-12-20T12:00:25.000Z"


def test_unknown_scan_same_millisecond_full_page_fails_closed(harness):
    """同毫秒满页且窗口无法再拆分：按 PAGINATION_INCOMPLETE 退避，
    不改状态、不丢成交、不进入终态、不无限重试。"""
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        created_at=NOW,
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    rows = [
        {
            "ordId": f"other-{i}",
            "clOrdId": f"OTHER{i}",
            "instId": "BTC-USDT-SWAP",
            "ts": 1,
            "tradeId": f"t{i}",
        }
        for i in range(deepcoin.PAGE_LIMIT)
    ]
    fake.client.list_fills_results.append(ReadResult(rows))
    real_execution._reset_reconcile_rotation()

    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    assert fake.fills == []
    raw = intent["raw_last_response"]
    assert raw["unknown_scan"]["read_failures"] == 1
    assert raw["unknown_scan"]["last_read_failure"] == "PAGINATION_INCOMPLETE"
    assert raw["unknown_next_retry_at"] == "2026-12-20T12:00:05.000Z"
    assert all(call[0] != "place_order" for call in fake.client.calls)
    calls_before = len(fake.client.calls)
    real_execution.reconcile_real_intents(
        fake.conn, now=NOW + timedelta(seconds=4)
    )
    assert len(fake.client.calls) == calls_before


def test_unknown_history_old_ordered_full_page_continues_until_empty_page(harness):
    """history 满页且 cTime 旧且新→旧有序时也不得提前终止：按 after 游标
    继续翻页，直到空页/非满页才按无匹配重置扫描。"""
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        created_at=NOW - timedelta(seconds=100),
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    old_ms = int((NOW - timedelta(seconds=1000)).timestamp() * 1000)
    rows = [
        _with_identity(
            fake,
            {
                "ordId": str(1000 - i),
                "clOrdId": f"OTHER{i:018d}"[:20],
                "state": "filled",
                "accFillSz": "0",
                # 新→旧非递增有序：cTime 随时间递减。
                "cTime": str(old_ms - i * 10),
            },
        )
        for i in range(deepcoin.PAGE_LIMIT)
    ]
    fake.client.list_history_results.append(ReadResult(rows))
    fake.client.list_history_results.append(ReadResult([]))
    real_execution._reset_reconcile_rotation()

    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert [call[0] for call in fake.client.calls] == [
        "list_pending",
        "list_fills",
        "list_history",
        "list_history",
    ]
    history_calls = [c for c in fake.client.calls if c[0] == "list_history"]
    assert history_calls[1][2] == "901"  # 第一页最后 ordId
    raw = intent["raw_last_response"]
    assert raw["unknown_attempts"] == 1
    assert raw["unknown_next_retry_at"] == "2026-12-20T12:00:05.000Z"
    assert "unknown_scan" not in raw


# ---------------------------------------------------------------------------
# 第 23 轮：F-37 两阶段提交标记、人工处置终态与确定性动作
# ---------------------------------------------------------------------------


def test_submit_marks_prepared_then_started_unknown_before_post(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    observed: dict[str, object] = {}

    def place(payload):
        fake.client.calls.append(("place_order", copy.deepcopy(payload)))
        intent = fake.intents[1]
        observed.update(
            {
                "state": intent["state"],
                "last_reason": intent.get("last_reason"),
                "prepared": intent.get("submit_prepared_at"),
                "started": intent.get("submit_started_at"),
                "venue": intent.get("venue_order_id"),
                "order_status": fake.orders[10]["status"],
            }
        )
        return Accepted("9001", {})

    fake.client.place_order = place
    real_execution.process_real_order(fake.conn, order)
    # 发 POST 前意图已处于 UNKNOWN（started 标记已提交），订单已 SUBMITTED。
    assert observed == {
        "state": "UNKNOWN",
        "last_reason": "SUBMIT_IN_FLIGHT",
        "prepared": NOW,
        "started": NOW,
        "venue": None,
        "order_status": "SUBMITTED",
    }
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "9001"
    assert intent["submit_prepared_at"] == NOW
    assert intent["submit_started_at"] == NOW
    assert _order_row(fake)["status"] == "SUBMITTED"
    assert len(_place_calls(fake)) == 1
    assert fake.conn.rollbacks == 0


def test_mark_submit_prepared_failure_rolls_back_no_post(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setattr(
        real_execution.db, "mark_submit_prepared", lambda conn, iid: False
    )
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert fake.conn.rollbacks == 1
    assert fake.conn.commits == 0
    assert _intent_row(fake)["state"] == "SENDING"
    assert _intent_row(fake)["submit_started_at"] is None


def test_mark_submit_started_loser_rolls_back_no_post_then_converges(harness, monkeypatch):
    """prepared 已提交但 start CAS 失败（被其它路径收敛）：绝不 POST；
    重启后 reconcile 在 60s 后本地收敛 SUBMIT_NOT_STARTED。"""
    fake = harness
    order = fake.add_order()
    fake.add_intent()
    monkeypatch.setattr(
        real_execution.db, "mark_submit_started", lambda conn, iid: False
    )
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert all(call[0] != "place_order" for call in fake.client.calls)
    calls_after_prepare = len(fake.client.calls)
    assert _order_row(fake)["status"] == "SUBMITTED"
    intent = _intent_row(fake)
    assert intent["state"] == "SENDING"
    assert intent["submit_prepared_at"] == NOW
    assert intent["submit_started_at"] is None

    # 未满 60s：保持 SENDING，零请求。
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 0
    assert _intent_row(fake)["state"] == "SENDING"
    assert len(fake.client.calls) == calls_after_prepare
    # 满 60s：本地收敛 REJECTED/REJECTED，reason SUBMIT_NOT_STARTED，零 POST。
    assert (
        real_execution.reconcile_real_intents(
            fake.conn, now=NOW + timedelta(seconds=60)
        )
        == 1
    )
    intent = _intent_row(fake)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "SUBMIT_NOT_STARTED"
    order = _order_row(fake)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "SUBMIT_NOT_STARTED"
    assert _place_calls(fake) == []
    assert len(fake.client.calls) == calls_after_prepare


def test_prepared_sending_timeout_cas_loser_and_legacy_sending_untouched(harness, monkeypatch):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="SENDING",
        submit_prepared_at=NOW - timedelta(seconds=61),
        last_submitted_at=NOW - timedelta(seconds=61),
        order_status="SUBMITTED",
    )
    # 模拟并发：mark_submit_started 先成功（或已被其它路径推进），收敛 CAS 0 行。
    monkeypatch.setattr(
        real_execution.db, "reject_prepared_sending_intent",
        lambda conn, iid, reason, detail=None: False,
    )
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 0
    assert _intent_row(fake)["state"] == "SENDING"
    assert _order_row(fake)["status"] == "SUBMITTED"
    assert fake.client.calls == []

    # 旧版 SENDING（无 prepared/started）保持既有 SENDING_TIMEOUT -> UNKNOWN。
    fake2 = _switch_fake(FakeDb())
    fake2.add_order()
    fake2.add_intent(
        state="SENDING",
        last_submitted_at=NOW - timedelta(seconds=61),
        send_attempts=1,
    )
    assert real_execution.reconcile_real_intents(fake2.conn, now=NOW) == 1
    assert _intent_row(fake2)["state"] == "UNKNOWN"
    assert _intent_row(fake2)["last_reason"] == "SENDING_TIMEOUT"
    assert fake2.client.calls == []


def test_mark_started_compat_sending_with_started_at_times_out_to_unknown(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="SENDING",
        submit_prepared_at=NOW - timedelta(seconds=61),
        submit_started_at=NOW - timedelta(seconds=61),
        last_submitted_at=NOW - timedelta(seconds=61),
        order_status="SUBMITTED",
    )
    # started_at 非空即按兼容路径 SENDING_TIMEOUT -> UNKNOWN，不本地拒绝。
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["last_reason"] == "SENDING_TIMEOUT"
    assert _order_row(fake)["status"] == "SUBMITTED"


def test_unknown_escalates_to_manual_review_before_backoff_and_scan(
    harness, monkeypatch
):
    fake = harness
    order = fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        send_attempts=1,
        submit_started_at=NOW - timedelta(seconds=3601),
        last_submitted_at=NOW - timedelta(seconds=3602),
        created_at=NOW - timedelta(seconds=3603),
        raw_last_response={
            "unknown_reason": "TIMEOUT",
            "unknown_search_attempted": ["list_pending"],
            "unknown_attempts": 2,
            # 退避门远未到期也不得阻止期限转人工终态。
            "unknown_next_retry_at": "2026-12-20T13:00:00.000Z",
            "unknown_scan": {
                "scan_version": 2,
                "stage": "fills",
                "pending_index": 1,
                "fills_windows": [[1000, 2000]],
                "history_after": None,
                "history_pages": 0,
                "rows_scanned": 5,
                "read_failures": 1,
                "last_read_failure": "TIMEOUT",
            },
        },
    )
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    assert fake.client.calls == []  # 期限检查先于扫描/退避
    intent = _intent_row(fake)
    assert intent["state"] == "MANUAL_REVIEW"
    assert intent["last_reason"] == "SUBMIT_UNCERTAIN_MANUAL_REVIEW"
    assert "manual review" in str(intent["last_detail"])
    assert _order_row(fake, order["id"])["status"] == "SUBMITTED"
    review = intent["raw_last_response"]["manual_review"]
    assert review["reason"] == "SUBMIT_UNCERTAIN"
    assert review["clOrdId"] == intent["client_order_id"]
    assert review["instId"] == "BTC-USDT-SWAP"
    assert review["submit_started_at"] == deepcoin.iso_timestamp(
        NOW - timedelta(seconds=3601)
    )
    assert review["last_submitted_at"] == deepcoin.iso_timestamp(
        NOW - timedelta(seconds=3602)
    )
    assert review["created_at"] == deepcoin.iso_timestamp(
        NOW - timedelta(seconds=3603)
    )
    assert review["send_attempts"] == 1
    assert review["unknown_scan"]["stage"] == "fills"
    assert review["unknown_scan"]["windows"] == [[1000, 2000]]
    assert review["unknown_scan"]["history"] == {"after": None, "pages": 0}
    assert review["unknown_scan"]["rows_scanned"] == 5
    assert review["unknown_scan"]["read_failures"] == 1
    assert review["unknown_scan"]["last_read_failure"] == "TIMEOUT"
    assert review["exchange_match_found"] is False
    assert review["next_actions"] == [
        "verify_exchange_order_by_cl_ord_id",
        "resolve_manual_review_intent(decision='not_submitted')",
        "resolve_manual_review_intent(decision='bind', venue_order_id=...)",
    ]
    # 保留既有 raw 关键字段。
    assert intent["raw_last_response"]["unknown_reason"] == "TIMEOUT"
    assert intent["raw_last_response"]["unknown_attempts"] == 2

    # MANUAL_REVIEW 为人工终态：list_reconcile_intents 不带出、不自动扫描/推进。
    assert fake.list_reconcile_intents(fake.conn) == []
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 0
    assert fake.client.calls == []
    assert (
        real_execution._reconcile_one(
            fake.conn, {"id": 1}, now=NOW, http_client=None
        )
        is False
    )
    assert _intent_row(fake)["state"] == "MANUAL_REVIEW"


def test_manual_review_escalation_does_not_overwrite_terminal_order(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        send_attempts=1,
        submit_started_at=NOW - timedelta(seconds=3601),
    )
    fake.orders[order["id"]]["status"] = "FILLED"
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    assert _intent_row(fake)["state"] == "MANUAL_REVIEW"
    assert _order_row(fake)["status"] == "FILLED"


def test_unknown_manual_review_after_threshold_env_parsing(monkeypatch):
    for bad in ("", "abc", "0", "-1", "nan", "inf"):
        monkeypatch.setenv(
            real_execution.UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR, bad
        )
        assert real_execution._unknown_manual_review_after_sec() == 3600.0
    monkeypatch.setenv(
        real_execution.UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR, "30.5"
    )
    assert real_execution._unknown_manual_review_after_sec() == 30.5
    monkeypatch.delenv(
        real_execution.UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR, raising=False
    )
    assert real_execution._unknown_manual_review_after_sec() == 3600.0


def test_unknown_manual_review_due_prefers_started_then_submitted_then_created(harness, monkeypatch):
    monkeypatch.setenv(
        real_execution.UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR, "10"
    )
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        submit_started_at=NOW - timedelta(seconds=20),
        last_submitted_at=NOW - timedelta(seconds=1),
        created_at=NOW - timedelta(seconds=1),
    )
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    assert _intent_row(fake)["state"] == "MANUAL_REVIEW"

    fake2 = _switch_fake(FakeDb())
    fake2.add_order()
    fake2.add_intent(
        state="UNKNOWN",
        submit_started_at=None,
        last_submitted_at=NOW - timedelta(seconds=20),
        created_at=NOW - timedelta(seconds=1),
    )
    assert real_execution.reconcile_real_intents(fake2.conn, now=NOW) == 1
    assert _intent_row(fake2)["state"] == "MANUAL_REVIEW"

    fake3 = _switch_fake(FakeDb())
    fake3.add_order()
    fake3.add_intent(
        state="UNKNOWN",
        submit_started_at=None,
        last_submitted_at=None,
        created_at=NOW - timedelta(seconds=20),
    )
    assert real_execution.reconcile_real_intents(fake3.conn, now=NOW) == 1
    assert _intent_row(fake3)["state"] == "MANUAL_REVIEW"


def test_manual_review_blocks_new_open_conflict(harness):
    fake = harness
    fake.add_order(order_id=10)
    fake.add_intent(intent_id=1, order_id=10, state="MANUAL_REVIEW")
    fake.add_order(order_id=11)
    fake.add_intent(intent_id=2, order_id=11, state="UNKNOWN")
    conflict = fake.real_intent_conflict(
        fake.conn,
        account_id=2,
        inst_id="BTC-USDT-SWAP",
        trade_task_id=7,
        exclude_intent_id=2,
    )
    assert conflict == "UNKNOWN_ORDER_PENDING"
    # 不同交易任务也视为占用（D3）。
    conflict_other = fake.real_intent_conflict(
        fake.conn,
        account_id=2,
        inst_id="BTC-USDT-SWAP",
        trade_task_id=99,
        exclude_intent_id=2,
    )
    assert conflict_other == "D3_TRADE_OCCUPIED"


def test_process_manual_review_maps_new_order_to_submitted_without_send(harness):
    fake = harness
    order = fake.add_order()
    fake.add_intent(state="MANUAL_REVIEW")
    fake.orders[10]["status"] = "NEW"
    real_execution.process_real_order(fake.conn, order)
    assert _place_calls(fake) == []
    assert fake.client.calls == []
    assert _order_row(fake)["status"] == "SUBMITTED"
    assert _intent_row(fake)["state"] == "MANUAL_REVIEW"
    assert fake.conn.rollbacks == 0

    # 终态订单不被覆写。
    fake.orders[10]["status"] = "REJECTED"
    real_execution.process_real_order(fake.conn, _order_row(fake))
    assert _order_row(fake)["status"] == "REJECTED"
    assert _place_calls(fake) == []


def test_resolve_manual_review_not_submitted_success_and_errors(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent(
        state="MANUAL_REVIEW",
        raw_last_response={"manual_review": {"reason": "SUBMIT_UNCERTAIN"}},
    )
    fake.orders[10]["status"] = "SUBMITTED"
    result = real_execution.resolve_manual_review_intent(
        fake.conn, 1, decision="not_submitted", detail="operator checked exchange"
    )
    assert result == "REJECTED"
    intent = _intent_row(fake)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "MANUAL_REVIEW_NOT_SUBMITTED"
    assert intent["last_detail"] == "operator checked exchange"
    assert intent["venue_order_id"] is None
    order_row = _order_row(fake)
    assert order_row["status"] == "REJECTED"
    assert order_row["reject_reason"] == "MANUAL_REVIEW_NOT_SUBMITTED"
    assert fake.client.calls == []
    assert _place_calls(fake) == []

    # 错误 decision / 状态 / 已绑定 / 已有成交 -> ValueError，无副作用。
    fake2 = _switch_fake(FakeDb())
    fake2.add_order()
    fake2.add_intent(state="OPEN", venue_order_id="55")
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            fake2.conn, 1, decision="bogus"
        )
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            fake2.conn, 1, decision="not_submitted"
        )
    assert _intent_row(fake2)["state"] == "OPEN"

    fake3 = _switch_fake(FakeDb())
    fake3.add_order()
    fake3.add_intent(state="MANUAL_REVIEW")
    fake3.intents[1]["venue_order_id"] = "55"
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            fake3.conn, 1, decision="not_submitted"
        )
    assert _intent_row(fake3)["state"] == "MANUAL_REVIEW"

    fake4 = _switch_fake(FakeDb())
    fake4.add_order()
    fake4.add_intent(state="MANUAL_REVIEW", filled_contracts=D("1"))
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            fake4.conn, 1, decision="not_submitted"
        )
    assert _intent_row(fake4)["state"] == "MANUAL_REVIEW"
    assert _order_row(fake4)["status"] == "SUBMITTED"

    # 并发 CAS 失败 -> RuntimeError，不写订单。
    fake5 = _switch_fake(FakeDb())
    fake5.add_order()
    fake5.add_intent(state="MANUAL_REVIEW")
    monkeypatch.setattr(
        real_execution.db,
        "reject_manual_review_intent",
        lambda conn, iid, reason, detail=None: False,
    )
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            fake5.conn, 1, decision="not_submitted"
        )
    assert _intent_row(fake5)["state"] == "MANUAL_REVIEW"
    assert _order_row(fake5)["status"] == "SUBMITTED"


def test_resolve_manual_review_bind_success_and_errors(harness, monkeypatch):
    fake = harness
    order = fake.add_order()
    fake.add_intent(state="MANUAL_REVIEW")
    fake.orders[10]["status"] = "SUBMITTED"
    row = _with_identity(
        fake,
        {"ordId": "55", "state": "live", "accFillSz": "0"},
    )
    fake.client.get_order_results.append(ReadResult([row]))
    assert (
        real_execution.resolve_manual_review_intent(
            fake.conn, 1, decision="bind", venue_order_id="55"
        )
        == "OPEN"
    )
    intent = _intent_row(fake)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == "55"
    assert intent["last_reason"] is None
    assert intent["last_detail"] is None
    assert intent["raw_last_response"] == row
    order_row = _order_row(fake)
    assert order_row["venue_order_id"] == "55"
    assert order_row["venue"] == "DEEPCOIN"
    assert order_row["status"] == "SUBMITTED"
    assert _place_calls(fake) == []
    assert fake.client.calls == [("get_order", "BTC-USDT-SWAP", "55")]

    def _manual_fake():
        f = _switch_fake(FakeDb())
        f.add_order()
        f.add_intent(state="MANUAL_REVIEW")
        f.orders[10]["status"] = "SUBMITTED"
        return f

    # 缺少 ordId / 错误 state -> ValueError。
    f0 = _manual_fake()
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            f0.conn, 1, decision="bind"
        )
    assert _intent_row(f0)["state"] == "MANUAL_REVIEW"
    f0.intents[1]["state"] = "OPEN"
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            f0.conn, 1, decision="bind", venue_order_id="55"
        )
    assert _intent_row(f0)["state"] == "OPEN"

    # 身份不匹配（clOrdId 不同）-> RuntimeError，不绑定不改状态。
    f1 = _manual_fake()
    bad_row = _with_identity(
        f1,
        {"ordId": "55", "state": "live", "accFillSz": "0"},
        clOrdId="TPWRONG000000000001",
    )
    f1.client.get_order_results.append(ReadResult([bad_row]))
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            f1.conn, 1, decision="bind", venue_order_id="55"
        )
    assert _intent_row(f1)["state"] == "MANUAL_REVIEW"
    assert _intent_row(f1)["venue_order_id"] is None
    assert _order_row(f1)["venue_order_id"] is None

    # ordId 与请求不符 -> RuntimeError。
    f2 = _manual_fake()
    wrong_ord = _with_identity(
        f2, {"ordId": "66", "state": "live", "accFillSz": "0"}
    )
    f2.client.get_order_results.append(ReadResult([wrong_ord]))
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            f2.conn, 1, decision="bind", venue_order_id="55"
        )
    assert _intent_row(f2)["state"] == "MANUAL_REVIEW"

    # ReadFailed / 无行 -> RuntimeError。
    f3 = _manual_fake()
    f3.client.get_order_results.append(ReadFailed("TIMEOUT"))
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            f3.conn, 1, decision="bind", venue_order_id="55"
        )
    assert _intent_row(f3)["state"] == "MANUAL_REVIEW"

    f4 = _manual_fake()
    f4.client.get_order_results.append(ReadResult([]))
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            f4.conn, 1, decision="bind", venue_order_id="55"
        )
    assert _intent_row(f4)["state"] == "MANUAL_REVIEW"

    # 唯一约束冲突 -> RuntimeError，回滚，不覆盖。
    f5 = _manual_fake()
    f5.raise_unique_on_manual_bind = True
    f5.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    f5, {"ordId": "55", "state": "live", "accFillSz": "0"}
                )
            ]
        )
    )
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            f5.conn, 1, decision="bind", venue_order_id="55"
        )
    assert _intent_row(f5)["state"] == "MANUAL_REVIEW"
    assert _intent_row(f5)["venue_order_id"] is None
    assert _order_row(f5)["venue_order_id"] is None


def test_resolve_manual_review_bind_then_reconcile_syncs_fill_without_post(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(state="MANUAL_REVIEW")
    fake.orders[10]["status"] = "SUBMITTED"
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake, {"ordId": "55", "state": "live", "accFillSz": "0"}
                )
            ]
        )
    )
    assert (
        real_execution.resolve_manual_review_intent(
            fake.conn, 1, decision="bind", venue_order_id="55"
        )
        == "OPEN"
    )
    fill = _with_identity(
        fake,
        {
            "tradeId": "t-bind-1",
            "ordId": "55",
            "fillPx": "100000",
            "fillSz": "3",
            "feeCcy": "USDT",
            "fee": "0.09",
            "side": "buy",
            "posSide": "long",
        },
    )
    fake.client.get_order_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {"ordId": "55", "state": "filled", "accFillSz": "3"},
                )
            ]
        )
    )
    fake.client.list_fills_results.append(ReadResult([fill]))
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    intent = _intent_row(fake)
    assert intent["state"] == "FILLED"
    assert intent["filled_contracts"] == D("3")
    assert _order_row(fake)["status"] == "FILLED"
    assert len(fake.fills) == 1
    assert all(call[0] != "place_order" for call in fake.client.calls)


# ---------------------------------------------------------------------------
# 第 23 轮：F-35 唯一成交计量、旧 scan 兼容、history 提前停止加固与延迟上界
# ---------------------------------------------------------------------------


def test_unique_fill_rows_count_dedupes_trade_id_and_missing_keys():
    rows = [
        {"tradeId": "t1", "x": 1},
        {"tradeId": "t1", "x": 2},
        {"x": 1},
        {"x": 1},
        {"tradeId": ""},
        "raw",
    ]
    # t1 计 1；两个相同缺失 tradeId 行按确定性内容键计 1；空 tradeId 同内容；raw 1。
    assert real_execution._unique_fill_rows_count(rows) == 4
    assert real_execution._unique_fill_rows_count([]) == 0


def test_load_unknown_scan_legacy_version_resets_rows_scanned_keeps_cursor(harness):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={
            "unknown_reason": "TIMEOUT",
            "unknown_scan": {
                "stage": "fills",
                "pending_index": 3,
                "fills_windows": [[100, 200], [150, 180]],
                "history_after": "cursor-1",
                "history_pages": 2,
                "rows_scanned": 100001,
                "read_failures": 2,
                "last_read_failure": "TIMEOUT",
            },
        },
    )
    intent = _intent_row(fake)
    loaded = real_execution._load_unknown_scan(intent, 500)
    assert loaded["scan_version"] == 2
    assert loaded["rows_scanned"] == 0  # 旧版虚高计数清零
    assert loaded["stage"] == "fills"
    assert loaded["pending_index"] == 3
    assert loaded["fills_windows"] == [[100, 200], [150, 180]]
    assert loaded["history_after"] == "cursor-1"
    assert loaded["history_pages"] == 2
    assert loaded["read_failures"] == 2
    assert loaded["last_read_failure"] == "TIMEOUT"

    fresh = real_execution._new_unknown_scan(intent, 500)
    assert fresh["scan_version"] == 2
    # version 2 保留既有计数。
    intent["raw_last_response"] = {
        "unknown_scan": {
            "scan_version": 2,
            "stage": "fills",
            "fills_windows": [[100, 200]],
            "rows_scanned": 42,
        }
    }
    loaded_v2 = real_execution._load_unknown_scan(intent, 500)
    assert loaded_v2["rows_scanned"] == 42


def test_unknown_fills_parent_full_not_counted_leaf_dedupes(harness, monkeypatch):
    """满页父窗不计 rows_scanned；叶子窗口按唯一 tradeId 计一次。
    旧实现会在父页累计 100 后立即 PAGINATION_INCOMPLETE。"""
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    monkeypatch.setattr(deepcoin, "MAX_FILL_ROWS", 20)
    parent_rows = [
        {
            "ordId": f"parent-{i}",
            "clOrdId": f"OTHER{i:018d}"[:20],
            "tradeId": "dup-parent",
        }
        for i in range(deepcoin.PAGE_LIMIT)
    ]
    leaf_low: list[dict] = []
    leaf_high = [
        {"ordId": "h1", "clOrdId": "OTHERH1", "tradeId": "dup-leaf"},
        {"ordId": "h2", "clOrdId": "OTHERH2", "tradeId": "dup-leaf"},
        {"ordId": "h3", "clOrdId": "OTHERH3", "tradeId": "t-high-3"},
    ]
    fake.client.list_fills_results.extend(
        [ReadResult(parent_rows), ReadResult(leaf_low), ReadResult(leaf_high)]
    )
    real_execution._reset_reconcile_rotation()
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    raw = intent["raw_last_response"]
    assert raw["unknown_scan"]["rows_scanned"] == 2  # dup-leaf 1 + t-high-3 1
    assert raw["unknown_scan"]["read_failures"] == 0
    assert raw["unknown_scan"]["stage"] == "history"
    assert raw.get("unknown_attempts") in (None, 0)  # 预算耗尽尚未 finish
    # 父页 1 + 子窗 2 + pending 1 = 4 页预算，未触达 MAX_FILL_ROWS。
    assert [call[0] for call in fake.client.calls] == [
        "list_pending",
        "list_fills",
        "list_fills",
        "list_fills",
    ]


def test_unknown_fills_true_unique_over_limit_still_fails_closed(harness, monkeypatch):
    fake = harness
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    monkeypatch.setattr(deepcoin, "MAX_FILL_ROWS", 3)
    leaf = [
        {"ordId": f"o{i}", "clOrdId": f"OTHER{i}", "tradeId": f"t{i}"}
        for i in range(4)
    ]
    fake.client.list_fills_results.append(ReadResult(leaf))
    real_execution._reset_reconcile_rotation()
    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    raw = intent["raw_last_response"]
    assert raw["unknown_scan"]["rows_scanned"] == 4
    assert raw["unknown_scan"]["read_failures"] == 1
    assert raw["unknown_scan"]["last_read_failure"] == "PAGINATION_INCOMPLETE"
    assert raw["unknown_next_retry_at"] == "2026-12-20T12:00:05.000Z"
    assert all(call[0] != "place_order" for call in fake.client.calls)


def test_unknown_fills_cross_boundary_unique_count_bounded(harness, monkeypatch):
    """150 个唯一成交跨父窗/子窗边界（含 ts=mid 与 mid+1）：每个恰好计一次。"""
    fake = harness
    created_at = NOW - timedelta(seconds=10)
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        created_at=created_at,
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    begin_ms = int(created_at.timestamp() * 1000)
    end_ms = int(NOW.timestamp() * 1000)
    mid = (begin_ms + end_ms) // 2
    fills: list[dict] = []
    for i in range(75):
        ts = begin_ms + i if i < 74 else mid
        fills.append(
            {"ordId": f"sw-{i}", "clOrdId": f"OTHER{i:018d}"[:20],
             "tradeId": f"sw-{i}", "ts": ts}
        )
    for i in range(75):
        ts = mid + 1 + i if i > 0 else mid + 1
        fills.append(
            {"ordId": f"ne-{i}", "clOrdId": f"OTHERN{i:018d}"[:20],
             "tradeId": f"ne-{i}", "ts": ts}
        )

    class WindowedClient:
        def __init__(self):
            self.calls: list[tuple[str, int, int]] = []
            self.windows: list[tuple[int, int]] = []

        def pending_page(self, inst_id=None, index=1):
            self.calls.append(("pending", index, index))
            return deepcoin.PageResult(rows=[], full=False)

        def fills_window_page(self, inst_id, ord_id, begin, end):
            self.windows.append((int(begin), int(end)))
            matched = [
                row for row in fills if int(begin) <= row["ts"] <= int(end)
            ]
            matched.sort(key=lambda row: (row["ts"], row["tradeId"]))
            return deepcoin.PageResult(
                rows=matched[: deepcoin.PAGE_LIMIT],
                full=len(matched) >= deepcoin.PAGE_LIMIT,
            )

        def history_page(self, inst_id, after=None):
            return deepcoin.HistoryPage(rows=[], full=False, last_ord_id=None)

    client = WindowedClient()
    monkeypatch.setattr(
        real_execution, "_make_deepcoin_client", lambda http, creds: client
    )
    monkeypatch.delenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", raising=False)
    saved_scans: list[dict] = []
    original_save = real_execution._save_unknown_scan

    def spy_save(conn, intent, raw, scan):
        saved_scans.append(copy.deepcopy(scan))
        return original_save(conn, intent, raw, scan)

    monkeypatch.setattr(real_execution, "_save_unknown_scan", spy_save)
    real_execution._reset_reconcile_rotation()
    real_execution.reconcile_real_intents(fake.conn, now=NOW)

    # 根窗 full 分裂一次；两个叶子各 75 行均非满，全部唯一计 150 次。
    assert len(client.windows) == 3
    assert len(set(client.windows)) == 3
    assert client.windows[0] == (begin_ms, end_ms)
    assert set(client.windows[1:]) == {
        (begin_ms, mid),
        (mid + 1, end_ms),
    }
    assert saved_scans
    assert max(scan["rows_scanned"] for scan in saved_scans) == 150
    # 每个成交（含 mid / mid+1 边界）只计一次：最终计数恰为 150。
    assert saved_scans[-1]["rows_scanned"] == 150
    assert saved_scans[-1]["scan_version"] == 2
    assert _intent_row(fake)["state"] == "UNKNOWN"


def test_unknown_history_old_ordered_full_pages_follow_after_cursor_until_non_full(
    harness,
):
    """旧且新→旧有序的多个满页不会早停：按 after 游标续翻，轮预算耗尽保存
    游标，下一轮继续直至非满页才按无匹配结束。"""
    fake = harness
    created_at = NOW - timedelta(seconds=1000)
    created_ms = int(created_at.timestamp() * 1000)
    fake.add_order()
    fake.add_intent(
        state="UNKNOWN",
        created_at=created_at,
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    old_base = created_ms - 1_000_000
    page1 = [
        _with_identity(
            fake,
            {
                "ordId": str(5000 - i),
                "clOrdId": f"OTHER{i:018d}"[:20],
                "state": "filled",
                "accFillSz": "0",
                "cTime": str(old_base - i * 10),
            },
        )
        for i in range(deepcoin.PAGE_LIMIT)
    ]
    page2 = [
        _with_identity(
            fake,
            {
                "ordId": str(4900 - i),
                "clOrdId": f"PAGE2{i:017d}"[:20],
                "state": "filled",
                "accFillSz": "0",
                "cTime": str(old_base - 100_000 - i * 10),
            },
        )
        for i in range(deepcoin.PAGE_LIMIT)
    ]
    fake.client.list_history_results.append(ReadResult(page1))
    fake.client.list_history_results.append(ReadResult(page2))
    fake.client.list_history_results.append(ReadResult([]))
    real_execution._reset_reconcile_rotation()

    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    raw = intent["raw_last_response"]
    assert raw["unknown_scan"]["history_after"] == "4801"
    assert raw["unknown_scan"]["history_pages"] == 2
    assert "unknown_attempts" not in raw
    history_calls = [c for c in fake.client.calls if c[0] == "list_history"]
    assert [c[2] for c in history_calls] == [None, "4901"]

    real_execution.reconcile_real_intents(fake.conn, now=NOW)
    intent = _intent_row(fake)
    assert intent["state"] == "UNKNOWN"
    raw = intent["raw_last_response"]
    assert raw["unknown_attempts"] == 1
    assert raw["unknown_next_retry_at"] == "2026-12-20T12:00:05.000Z"
    assert "unknown_scan" not in raw
    history_calls = [c for c in fake.client.calls if c[0] == "list_history"]
    assert [c[2] for c in history_calls] == [None, "4901", "4801"]


@pytest.mark.parametrize(
    "bad_kind",
    ["missing", "zero", "negative", "bool", "nonnumeric", "unsorted", "skew"],
)
def test_unknown_history_bad_c_time_or_skew_does_not_stop_early(
    harness, bad_kind
):
    """history 首屏 cTime 异常/乱序/偏差：早停已移除，cTime 不决定停止，
    一律按 after 游标继续翻页找到目标订单。"""
    fake = harness
    created_at = NOW - timedelta(seconds=1000)
    created_ms = int(created_at.timestamp() * 1000)
    fake.add_order()
    intent_row = fake.add_intent(
        state="UNKNOWN",
        created_at=created_at,
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    cl_id = intent_row["client_order_id"]
    old_base = created_ms - 1_000_000
    rows = []
    for i in range(deepcoin.PAGE_LIMIT):
        row = _with_identity(
            fake,
            {
                "ordId": str(5000 - i),
                "clOrdId": f"OTHER{i:018d}"[:20],
                "state": "filled",
                "accFillSz": "0",
                "cTime": str(old_base - i * 10),
            },
        )
        if i == 0:
            if bad_kind == "missing":
                row.pop("cTime", None)
            elif bad_kind == "zero":
                row["cTime"] = "0"
            elif bad_kind == "negative":
                row["cTime"] = "-5"
            elif bad_kind == "bool":
                row["cTime"] = True
            elif bad_kind == "nonnumeric":
                row["cTime"] = "not-a-time"
            elif bad_kind == "unsorted":
                # 前两行 cTime 由旧→新（乱序）。
                pass
            elif bad_kind == "skew":
                # 全页新→旧有序，但最老值仅在 created_at 前 100s（<300s 余量）。
                row["cTime"] = str(created_ms - 100_000)
        if bad_kind == "skew" and i > 0:
            row["cTime"] = str(created_ms - 100_000 - i * 10)
        if bad_kind == "unsorted" and i == 1:
            row["cTime"] = str(old_base + 10_000)
        rows.append(row)
    fake.client.list_history_results.append(ReadResult(rows))
    target_row = _with_identity(
        fake,
        {
            "ordId": "target-1",
            "clOrdId": cl_id,
            "state": "canceled",
            "accFillSz": "0",
            "cTime": str(created_ms - 5000),
        },
    )
    fake.client.list_history_results.append(ReadResult([target_row]))
    real_execution._reset_reconcile_rotation()
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    intent = _intent_row(fake)
    assert intent["state"] == "CANCELED"
    assert intent["venue_order_id"] == "target-1"
    history_calls = [c for c in fake.client.calls if c[0] == "list_history"]
    assert len(history_calls) == 2


def test_unknown_history_old_ordered_full_page_requests_next_and_recovers_target(
    harness,
):
    """第一页满页、旧且 cTime 新→旧有序的无关订单：不得早停，必须请求
    after=第一页最后 ordId 的下一页并绑定命中目标（确定性回归 F-38）。"""
    fake = harness
    created_at = NOW - timedelta(seconds=1000)
    created_ms = int(created_at.timestamp() * 1000)
    fake.add_order()
    intent_row = fake.add_intent(
        state="UNKNOWN",
        created_at=created_at,
        raw_last_response={"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
    )
    cl_id = intent_row["client_order_id"]
    old_base = created_ms - 1_000_000
    rows = [
        _with_identity(
            fake,
            {
                "ordId": str(5000 - i),
                "clOrdId": f"OTHER{i:018d}"[:20],
                "state": "filled",
                "accFillSz": "0",
                "cTime": str(old_base - i * 10),
            },
        )
        for i in range(deepcoin.PAGE_LIMIT)
    ]
    fake.client.list_history_results.append(ReadResult(rows))
    fake.client.list_history_results.append(
        ReadResult(
            [
                _with_identity(
                    fake,
                    {
                        "ordId": "later-target",
                        "clOrdId": cl_id,
                        "state": "canceled",
                        "accFillSz": "0",
                    },
                )
            ]
        )
    )
    real_execution._reset_reconcile_rotation()
    assert real_execution.reconcile_real_intents(fake.conn, now=NOW) == 1
    intent = _intent_row(fake)
    assert intent["state"] == "CANCELED"
    assert intent["venue_order_id"] == "later-target"
    assert intent["raw_last_response"]["ordId"] == "later-target"
    assert _order_row(fake)["status"] == "CANCELLED"
    history_calls = [c for c in fake.client.calls if c[0] == "list_history"]
    assert len(history_calls) == 2
    assert history_calls[0][2] is None
    assert history_calls[1][2] == "4901"
    assert _place_calls(fake) == []
    assert fake.fills == []


def test_reconcile_round_latency_bounded_with_slow_full_pages(harness, monkeypatch):
    """确定性慢客户端测量：单轮请求数 <= limit*页预算，耗时受时间预算 +
    单意图最大页耗时约束；时间预算到达后不再开始新意图。"""
    import time

    fake = _switch_fake(FakeDb())
    for idx in range(6):
        oid = 30 + idx
        iid = 20 + idx
        fake.add_order(order_id=oid)
        fake.add_intent(
            intent_id=iid,
            order_id=oid,
            client_order_id=f"TP{idx:018d}"[:20],
            state="UNKNOWN",
            created_at=NOW - timedelta(seconds=5),
            raw_last_response={
                "unknown_reason": "TIMEOUT",
                "unknown_search_attempted": [],
            },
        )
    calls = {"n": 0}
    delay = 0.01

    def slow_pending(inst_id=None, index=1):
        calls["n"] += 1
        time.sleep(delay)
        rows = [
            {"ordId": f"p{index}-{i}", "clOrdId": f"OTHER{index}{i:012d}"[:20]}
            for i in range(deepcoin.PAGE_LIMIT)
        ]
        return deepcoin.PageResult(rows=rows, full=True)

    fake.client.pending_page = slow_pending
    monkeypatch.delenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", raising=False)
    monkeypatch.delenv("TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC", raising=False)
    real_execution._reset_reconcile_rotation()
    started = time.monotonic()
    updated = real_execution.reconcile_real_intents(
        fake.conn, limit=4, time_budget_sec=0.015, now=NOW
    )
    elapsed = time.monotonic() - started
    # 单意图最多 4 页（4*0.01s），已超过 0.015s 预算 → 只开始 1 个意图。
    assert calls["n"] == 4
    assert updated == 0
    assert len(fake.intents) == 6
    assert elapsed >= delay * 4 * 0.8
    assert elapsed < 1.5
    # 轮转游标停在本轮处理过的意图；其余意图后续轮次仍会被处理。
    assert real_execution._reconcile_cursor_id == 20
    # 再做一轮：预算足够时最多处理 limit=4 个意图，每意图 <=4 页。
    calls["n"] = 0
    started = time.monotonic()
    real_execution.reconcile_real_intents(
        fake.conn, limit=4, time_budget_sec=10.0, now=NOW
    )
    elapsed2 = time.monotonic() - started
    assert calls["n"] <= 4 * 4
    assert elapsed2 < 2.0
    print(
        f"reconcile latency: single-intent slow round={elapsed:.4f}s calls=4; "
        f"limit=4 full round={elapsed2:.4f}s calls={calls['n']}"
    )
    real_execution._reset_reconcile_rotation()


def test_reconcile_round_bounded_under_sustained_read_failures(harness, monkeypatch):
    import time

    fake = _switch_fake(FakeDb())
    for idx in range(5):
        oid = 40 + idx
        iid = 30 + idx
        fake.add_order(order_id=oid)
        fake.add_intent(
            intent_id=iid,
            order_id=oid,
            client_order_id=f"TP{idx:018d}"[:20],
            state="UNKNOWN",
            raw_last_response={
                "unknown_reason": "TIMEOUT",
                "unknown_search_attempted": [],
            },
        )

    def failing_pending(inst_id=None, index=1):
        fake.client.calls.append(("list_pending", inst_id, index))
        return ReadFailed("TIMEOUT")

    fake.client.pending_page = failing_pending
    real_execution._reset_reconcile_rotation()
    started = time.monotonic()
    real_execution.reconcile_real_intents(
        fake.conn, limit=5, time_budget_sec=5.0, now=NOW
    )
    elapsed = time.monotonic() - started
    # 每个意图读失败即止（1 次请求），意图数 <= limit，全部进入 5s 退避。
    assert len(fake.client.calls) == 5
    assert elapsed < 1.0
    assert all(
        intent["raw_last_response"]["unknown_next_retry_at"]
        == "2026-12-20T12:00:05.000Z"
        for intent in fake.intents.values()
    )
    immediate_calls = len(fake.client.calls)
    real_execution.reconcile_real_intents(
        fake.conn, limit=5, time_budget_sec=5.0, now=NOW
    )
    assert len(fake.client.calls) == immediate_calls  # 退避门内零请求
    real_execution._reset_reconcile_rotation()


# ---------------------------------------------------------------------------
# 第 25 轮：资金桶 advisory gate 契约与 F-40 CAS 静态约束
# ---------------------------------------------------------------------------


def test_bucket_gate_key_contract_matches_java():
    assert db.bucket_gate_key(1, 2) == "tradepulse:execution-bucket:v1:1:2"
    assert (
        db.bucket_gate_key("12", "34")
        == "tradepulse:execution-bucket:v1:12:34"
    )
    assert db.BUCKET_GATE_PREFIX != db.ACCOUNT_GATE_PREFIX
    for account_id, strategy_id in (
        (0, 1),
        (1, 0),
        (-1, 2),
        (1, -2),
        (None, 1),
        (1, None),
        (True, 1),
        ("", 1),
        ("abc", 1),
    ):
        with pytest.raises(db.BucketGateError):
            db.bucket_gate_key(account_id, strategy_id)


def test_account_gate_key_contract_matches_java():
    assert db.ACCOUNT_GATE_PREFIX == "tradepulse:execution-account:v1:"
    assert db.account_gate_key(1) == "tradepulse:execution-account:v1:1"
    assert (
        db.account_gate_key("12")
        == "tradepulse:execution-account:v1:12"
    )
    # 账户门与桶门命名空间互不混淆。
    assert db.account_gate_key(12) != db.bucket_gate_key(12, 12)
    assert db.account_gate_key(12) not in db.bucket_gate_key(12, 12)
    for bad in (0, -1, None, True, "", "abc"):
        with pytest.raises(db.BucketGateError):
            db.account_gate_key(bad)


def test_lock_execution_buckets_sorts_dedups_and_uses_java_sql():
    class _Cursor:
        def __init__(self, conn):
            self.conn = conn

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            text = " ".join(str(sql).split())
            self.conn.statements.append((text, params))
            if self.conn.fail_on is not None and self.conn.fail_on(text, params):
                raise self.conn.fail_exc

        def fetchone(self):
            if self.conn.fetchone_values:
                return self.conn.fetchone_values.pop(0)
            return None

    class _Conn:
        def __init__(
            self,
            fetchone_values=None,
            *,
            fail_on=None,
            fail_exc=None,
        ):
            self.statements: list[tuple[str, Any]] = []
            self.fetchone_values = list(fetchone_values or [])
            self.rollbacks = 0
            self.fail_on = fail_on
            self.fail_exc = fail_exc or RuntimeError("lock failed")

        def cursor(self, *args, **kwargs):
            return _Cursor(self)

        def rollback(self):
            self.rollbacks += 1

    conn = _Conn(fetchone_values=[{"previous_timeout": "17s"}])
    keys = [(2, 3), (1, 2), (2, 3), "tradepulse:execution-bucket:v1:1:2"]
    assert db.lock_execution_buckets(conn, keys) == ((1, 2), (2, 3))
    assert conn.rollbacks == 0
    assert conn.statements[0] == (
        "SELECT current_setting('lock_timeout') AS previous_timeout",
        None,
    )
    assert conn.statements[1] == ("SET LOCAL lock_timeout = '3s'", None)
    # 全局全序：先按 account_id 升序取账户门，再按 (account, strategy) 取桶门。
    assert [item[0] for item in conn.statements[2:6]] == [
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
    ]
    assert conn.statements[2][1] == ("tradepulse:execution-account:v1:1",)
    assert conn.statements[3][1] == ("tradepulse:execution-account:v1:2",)
    assert conn.statements[4][1] == ("tradepulse:execution-bucket:v1:1:2",)
    assert conn.statements[5][1] == ("tradepulse:execution-bucket:v1:2:3",)
    assert conn.statements[6] == (
        "SELECT set_config('lock_timeout', %s, true)",
        ("17s",),
    )
    assert len(conn.statements) == 7

    multi = _Conn(fetchone_values=[{"previous_timeout": "9s"}])
    assert db.lock_execution_buckets(
        multi, [(2, 9), (1, 5), (2, 3), (1, 5)]
    ) == ((1, 5), (2, 3), (2, 9))
    # 多账户：账户门 1,2 先全部取得，再按桶键全序取得 1:5,2:3,2:9。
    assert [params for _, params in multi.statements[2:7]] == [
        ("tradepulse:execution-account:v1:1",),
        ("tradepulse:execution-account:v1:2",),
        ("tradepulse:execution-bucket:v1:1:5",),
        ("tradepulse:execution-bucket:v1:2:3",),
        ("tradepulse:execution-bucket:v1:2:9",),
    ]
    assert multi.statements[7] == (
        "SELECT set_config('lock_timeout', %s, true)",
        ("9s",),
    )
    assert len(multi.statements) == 8

    combined = _Conn(fetchone_values=[{"previous_timeout": "5s"}])
    assert db._lock_execution_gates(
        combined, [7, 2], [(5, 9), (2, 3), (2, 3)]
    ) == ((2, 5, 7), ((2, 3), (5, 9)))
    assert [params for _, params in combined.statements[2:7]] == [
        ("tradepulse:execution-account:v1:2",),
        ("tradepulse:execution-account:v1:5",),
        ("tradepulse:execution-account:v1:7",),
        ("tradepulse:execution-bucket:v1:2:3",),
        ("tradepulse:execution-bucket:v1:5:9",),
    ]

    tuple_conn = _Conn(fetchone_values=[("17s",)])
    assert db.lock_execution_buckets(tuple_conn, [(1, 2)]) == ((1, 2),)
    assert tuple_conn.statements[-1] == (
        "SELECT set_config('lock_timeout', %s, true)",
        ("17s",),
    )

    empty = _Conn()
    assert db.lock_execution_buckets(empty, []) == ()
    assert empty.statements == []
    assert empty.rollbacks == 0

    bad = _Conn()
    with pytest.raises(db.BucketGateError):
        db.lock_execution_buckets(bad, [(0, 1)])
    assert bad.rollbacks == 1
    with pytest.raises(db.BucketGateError):
        db.lock_execution_buckets(_Conn(), ["not-a-key"])
    missing_timeout = _Conn()
    with pytest.raises(db.BucketGateError):
        db.lock_execution_buckets(missing_timeout, [(1, 2)])
    assert missing_timeout.rollbacks == 1
    assert [sql for sql, _ in missing_timeout.statements] == [
        "SELECT current_setting('lock_timeout') AS previous_timeout"
    ]

    lock_failed = _Conn(
        fetchone_values=[{"previous_timeout": "17s"}],
        fail_on=lambda sql, _params: "pg_advisory_xact_lock" in sql,
        fail_exc=RuntimeError("lock wait failed"),
    )
    with pytest.raises(db.BucketGateError, match="bucket gate lock failed: RuntimeError"):
        db.lock_execution_buckets(lock_failed, [(1, 2)])
    assert lock_failed.rollbacks == 1
    # 取门异常后不尝试恢复 timeout。
    assert not any(
        "set_config('lock_timeout'" in sql
        for sql, _ in lock_failed.statements
    )


def test_lock_execution_accounts_sorts_dedups_and_uses_java_sql():
    class _Cursor:
        def __init__(self, conn):
            self.conn = conn

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            self.conn.statements.append((" ".join(str(sql).split()), params))

        def fetchone(self):
            if self.conn.fetchone_values:
                return self.conn.fetchone_values.pop(0)
            return None

    class _Conn:
        def __init__(self, fetchone_values=None):
            self.statements: list[tuple[str, Any]] = []
            self.fetchone_values = list(fetchone_values or [])
            self.rollbacks = 0

        def cursor(self, *args, **kwargs):
            return _Cursor(self)

        def rollback(self):
            self.rollbacks += 1

    conn = _Conn(fetchone_values=[{"previous_timeout": "11s"}])
    assert db.lock_execution_accounts(conn, [3, 1, "2", 3]) == (1, 2, 3)
    assert conn.rollbacks == 0
    assert [sql for sql, _ in conn.statements] == [
        "SELECT current_setting('lock_timeout') AS previous_timeout",
        "SET LOCAL lock_timeout = '3s'",
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
        "SELECT set_config('lock_timeout', %s, true)",
    ]
    assert [params for _, params in conn.statements[2:5]] == [
        ("tradepulse:execution-account:v1:1",),
        ("tradepulse:execution-account:v1:2",),
        ("tradepulse:execution-account:v1:3",),
    ]
    assert conn.statements[-1][1] == ("11s",)

    tuple_conn = _Conn(fetchone_values=[("7s",)])
    assert db.lock_execution_accounts(tuple_conn, [4]) == (4,)
    assert tuple_conn.statements[-1] == (
        "SELECT set_config('lock_timeout', %s, true)",
        ("7s",),
    )

    empty = _Conn()
    assert db.lock_execution_accounts(empty, []) == ()
    assert empty.statements == []
    assert empty.rollbacks == 0

    for invalid in ([0], [-1], [None], [True], ["abc"], None):
        bad = _Conn()
        with pytest.raises(db.BucketGateError):
            db.lock_execution_accounts(bad, invalid)
        assert bad.rollbacks == 1
        assert bad.statements == []

    missing_timeout = _Conn()
    with pytest.raises(db.BucketGateError):
        db.lock_execution_accounts(missing_timeout, [1])
    assert missing_timeout.rollbacks == 1
    assert [sql for sql, _ in missing_timeout.statements] == [
        "SELECT current_setting('lock_timeout') AS previous_timeout"
    ]

    # 同事务重复取同账户门幂等（调用方与 apply_fill 可各调用一次）。
    repeated = _Conn(
        fetchone_values=[{"previous_timeout": "3s"}, {"previous_timeout": "3s"}]
    )
    assert db.lock_execution_accounts(repeated, [2]) == (2,)
    assert db.lock_execution_accounts(repeated, [2]) == (2,)
    assert repeated.rollbacks == 0
    assert len(repeated.statements) == 8


def test_apply_perp_fill_gates_before_row_locks_and_fails_closed_on_account_change():
    hint = {
        "id": 1,
        "account_id": 5,
        "allocation_id": None,
        "trade_task_id": None,
    }

    class _Cursor:
        def __init__(self, conn):
            self.conn = conn
            self.rows = []

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            text = " ".join(str(sql).split())
            self.conn.statements.append((text, params))
            if "SELECT current_setting('lock_timeout')" in text:
                self.rows = [{"previous_timeout": "17s"}]
            elif "FROM order_submit_intents WHERE id = %s FOR UPDATE" in text:
                self.rows = [{**hint, "account_id": 6}]
            elif "FROM order_submit_intents" in text:
                self.rows = [dict(hint)]
            else:
                self.rows = []

        def fetchone(self):
            return self.rows.pop(0) if self.rows else None

    class _Conn:
        def __init__(self):
            self.statements: list[tuple[str, Any]] = []
            self.commits = 0
            self.rollbacks = 0

        def cursor(self, *args, **kwargs):
            return _Cursor(self)

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    conn = _Conn()
    with pytest.raises(db.BucketGateError, match="account changed under gate"):
        db.apply_perp_fill(conn, 1, {"tradeId": "t1"})
    sqls = [sql for sql, _ in conn.statements]
    assert conn.commits == 0
    assert conn.rollbacks >= 1
    # 即使无桶键（legacy 非贡献意图）也先取 hint 账户门，且门 SQL 先于
    # FOR UPDATE 意图行锁与任何账户/订单/持仓读写。
    assert len(conn.statements) == 6
    assert sqls[0].startswith("SELECT id, account_id, allocation_id, trade_task_id")
    assert sqls[1] == "SELECT current_setting('lock_timeout') AS previous_timeout"
    assert sqls[2] == "SET LOCAL lock_timeout = '3s'"
    assert sqls[3] == (
        "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))"
    )
    assert conn.statements[3][1] == ("tradepulse:execution-account:v1:5",)
    assert sqls[4] == "SELECT set_config('lock_timeout', %s, true)"
    assert "FROM order_submit_intents WHERE id = %s FOR UPDATE" in sqls[5]
    assert not any("execution-bucket" in str(params) for _, params in conn.statements)
    assert not any(
        "SELECT cash FROM accounts" in sql
        or "SELECT strategy_id FROM orders" in sql
        or "FROM positions" in sql
        or sql.startswith(("UPDATE ", "INSERT ", "DELETE "))
        for sql in sqls
    )


def test_apply_perp_fill_fails_closed_when_bucket_keys_change_under_gate():
    hint = {
        "id": 1,
        "account_id": 5,
        "allocation_id": None,
        "trade_task_id": 7,
    }
    fresh = dict(hint)
    task_responses = [
        {"allocation_id": None, "account_id": 5, "strategy_id": 11},
        {"allocation_id": 30, "account_id": 5, "strategy_id": 11},
    ]

    class _Cursor:
        def __init__(self, conn):
            self.conn = conn
            self.rows = []

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            text = " ".join(str(sql).split())
            self.conn.statements.append((text, params))
            if "SELECT current_setting('lock_timeout')" in text:
                self.rows = [{"previous_timeout": "13s"}]
            elif "FROM order_submit_intents WHERE id = %s FOR UPDATE" in text:
                self.rows = [dict(fresh)]
            elif "FROM order_submit_intents" in text:
                self.rows = [dict(hint)]
            elif "FROM trade_tasks" in text:
                self.rows = [task_responses.pop(0)]
            elif "FROM strategy_allocations" in text:
                self.rows = [{"account_id": 5, "strategy_id": 12}]
            else:
                self.rows = []

        def fetchone(self):
            return self.rows.pop(0) if self.rows else None

    class _Conn:
        def __init__(self):
            self.statements: list[tuple[str, Any]] = []
            self.commits = 0
            self.rollbacks = 0

        def cursor(self, *args, **kwargs):
            return _Cursor(self)

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    conn = _Conn()
    with pytest.raises(db.BucketGateError, match="bucket keys changed under gate"):
        db.apply_perp_fill(conn, 1, {"tradeId": "t1"})
    sqls = [sql for sql, _ in conn.statements]
    assert conn.commits == 0
    assert conn.rollbacks >= 1
    # 索引 2 起依次：current_setting → SET LOCAL → 账户门 → 桶门 → restore。
    assert sqls[2] == "SELECT current_setting('lock_timeout') AS previous_timeout"
    assert sqls[3] == "SET LOCAL lock_timeout = '3s'"
    assert conn.statements[4][1] == ("tradepulse:execution-account:v1:5",)
    assert conn.statements[5][1] == ("tradepulse:execution-bucket:v1:5:11",)
    assert conn.statements[6] == (
        "SELECT set_config('lock_timeout', %s, true)",
        ("13s",),
    )
    row_lock_index = next(
        index
        for index, sql in enumerate(sqls)
        if "FROM order_submit_intents WHERE id = %s FOR UPDATE" in sql
    )
    assert row_lock_index == 7
    assert 2 < 3 < 4 < 5 < row_lock_index
    assert not any(
        "SELECT cash FROM accounts" in sql
        or "SELECT strategy_id FROM orders" in sql
        or "FROM positions" in sql
        or sql.startswith(("UPDATE ", "INSERT ", "DELETE "))
        for sql in sqls
    )


def test_apply_fill_and_margin_fill_take_account_gate_before_first_business_sql():
    for name in ("apply_fill", "apply_margin_fill"):
        src = inspect.getsource(getattr(db, name))
        require_pos = src.find("_require_trade_scope_schema(conn)")
        ready_pos = src.find("position_trade_task_schema_ready(conn)")
        gate_pos = src.find("lock_execution_accounts(conn, [account_id])")
        update_pos = src.find("UPDATE accounts SET cash = %s WHERE id = %s")
        assert require_pos != -1, name
        assert ready_pos != -1, name
        assert gate_pos != -1, name
        assert update_pos != -1, name
        assert require_pos < gate_pos, name
        assert ready_pos < gate_pos, name
        assert gate_pos < update_pos, name
        assert "lock_execution_buckets(" not in src, name


def test_intent_write_helpers_gate_before_update_source():
    helpers = (
        "update_submit_intent",
        "reject_unsent_sending_intent",
        "mark_submit_prepared",
        "mark_submit_started",
        "reject_prepared_sending_intent",
        "escalate_unknown_to_manual_review",
        "reject_manual_review_intent",
        "bind_manual_review_intent",
        "mark_intent_cancel_sending",
        "_mark_intent_booking_held",
    )
    for name in helpers:
        src = inspect.getsource(getattr(db, name))
        gate_pos = src.find("acquire_intent_bucket_gate(")
        update_pos = src.find("UPDATE order_submit_intents")
        assert gate_pos != -1, name
        assert update_pos != -1, name
        assert gate_pos < update_pos, name

    apply_src = inspect.getsource(db.apply_perp_fill)
    hint_pos = apply_src.find(
        "SELECT id, account_id, allocation_id, trade_task_id"
    )
    hint_account_pos = apply_src.find(
        'hint_account_id = _bucket_gate_id(hint.get("account_id"), "account_id")'
    )
    gate_pos = apply_src.find(
        "_lock_execution_gates(conn, initial_accounts, initial_keys)"
    )
    row_lock_pos = apply_src.find(
        "FROM order_submit_intents WHERE id = %s FOR UPDATE"
    )
    fresh_account_pos = apply_src.find("fresh_account_id = _bucket_gate_id(")
    fresh_keys_pos = apply_src.find(
        "fresh_keys = resolve_intent_bucket_keys(conn, intent)"
    )
    assert (
        hint_pos != -1
        and hint_account_pos != -1
        and gate_pos != -1
        and row_lock_pos != -1
        and fresh_account_pos != -1
        and fresh_keys_pos != -1
    )
    assert hint_pos < hint_account_pos < gate_pos < row_lock_pos
    assert row_lock_pos < fresh_account_pos < fresh_keys_pos
    assert "lock_execution_buckets(conn, initial_keys)" not in apply_src
    assert "_lock_intent_bucket" not in apply_src
    assert not hasattr(db, "_lock_intent_bucket")
    assert "current_state" not in apply_src
    assert "current_state=" not in apply_src

    process_src = inspect.getsource(real_execution.process_real_order)
    block_gate = process_src.find("db.acquire_intent_bucket_gate(conn, intent_id)")
    block_mark = process_src.find("if not db.mark_submitted(conn, order_id):")
    assert 0 <= block_gate < block_mark


def test_booking_held_update_requires_allowed_source_cas():
    dummy_conn = object()
    with pytest.raises(ValueError):
        db.update_submit_intent(
            dummy_conn, 1, state="BOOKING_HELD", last_reason="X"
        )
    for bad in (
        "MANUAL_REVIEW",
        "REJECTED",
        "FILLED",
        "CANCELED",
        "BOOKING_HELD",
    ):
        with pytest.raises(ValueError):
            db.update_submit_intent(
                dummy_conn,
                1,
                state="BOOKING_HELD",
                expected_state=bad,
            )
        with pytest.raises(ValueError):
            db.update_submit_intent(
                dummy_conn,
                1,
                state="BOOKING_HELD",
                expected_states=("UNKNOWN", bad),
            )
