"""StrategyBook fusion: in-memory store fixtures (no live DB)."""

from datetime import datetime, timezone
from uuid import UUID

from tradepulse_runtime.fusion_engine.engine import run_once
from tradepulse_runtime.fusion_engine.policy import (
    count_votes,
    pick_priority_winner,
    pick_unanimous_side,
    pick_vote_side,
    pick_weight_side,
    weighted_score,
)

BAR_T = datetime(2026, 8, 15, 1, 0, 0, tzinfo=timezone.utc)
BOOK_PUB = UUID("11111111-2222-3333-4444-555555555555")


class FakeFusionStore:
    """In-memory stand-in for fusion_engine.db."""

    def __init__(self) -> None:
        self.books: list[dict] = []
        self.members: list[dict] = []
        self.member_signals: list[dict] = []
        self.fusion_rows: list[dict] = []

    def list_books(self, _conn) -> list[dict]:
        return list(self.books)

    def list_members(self, _conn, book_id: int) -> list[dict]:
        return [m for m in self.members if m["book_id"] == book_id]

    def list_member_signals(self, _conn, strategy_ids: list[int], lookback: str) -> list[dict]:
        del lookback
        wanted = set(strategy_ids)
        return [s for s in self.member_signals if s["strategy_id"] in wanted]

    def insert_fusion_signal(self, _conn, row: dict) -> bool:
        key = (row["book_id"], row["instrument_id"], row["interval"], row["bar_time"])
        for existing in self.fusion_rows:
            existing_key = (
                existing["book_id"],
                existing["instrument_id"],
                existing["interval"],
                existing["bar_time"],
            )
            if existing_key == key:
                return False
        self.fusion_rows.append(dict(row))
        return True


def _book(*, book_id=1, policy="PRIORITY"):
    return {
        "id": book_id,
        "public_id": BOOK_PUB,
        "fusion_policy": policy,
        "asset_class": "CRYPTO",
    }


def _member(*, book_id=1, strategy_id=10, sort_order=0, weight=1, instrument_id="BTCUSDT", interval="1h"):
    return {
        "book_id": book_id,
        "strategy_id": strategy_id,
        "sort_order": sort_order,
        "weight": weight,
        "instrument_id": instrument_id,
        "interval": interval,
        "strategy_public_id": UUID(int=strategy_id),
        "strategy_status": "ACTIVE",
    }


def _sig(*, strategy_id, side, sort_order, bar_time=BAR_T, instrument_id="BTCUSDT", interval="1h"):
    return {
        "strategy_id": strategy_id,
        "sort_order": sort_order,
        "instrument_id": instrument_id,
        "interval": interval,
        "bar_time": bar_time,
        "side": side,
        "strength": "1.0",
        "payload": {"reason": f"{side}-from-{strategy_id}"},
        "strategy_public_id": UUID(int=strategy_id),
    }


def test_priority_lower_sort_order_wins_opposite_sides():
    winner = pick_priority_winner(
        [
            _sig(strategy_id=20, side="SELL", sort_order=1),
            _sig(strategy_id=10, side="BUY", sort_order=0),
        ]
    )
    assert winner is not None
    assert winner["strategy_id"] == 10
    assert winner["side"] == "BUY"


def test_run_once_priority_writes_winning_member_signal(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book()]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="SELL", sort_order=1),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 1
    row = store.fusion_rows[0]
    assert row["book_id"] == 1
    assert row["strategy_id"] is None
    assert row["side"] == "BUY"
    assert row["instrument_id"] == "BTCUSDT"
    assert row["bar_time"] == BAR_T
    assert row["payload"]["source"] == "FUSION"
    assert row["payload"]["winningStrategyId"] == 10
    assert row["payload"]["bookPublicId"] == str(BOOK_PUB)


def test_duplicate_bar_time_no_double_insert(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book()]
    store.members = [_member(strategy_id=10, sort_order=0)]
    store.member_signals = [_sig(strategy_id=10, side="BUY", sort_order=0)]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    assert run_once(conn=object()) == 1
    assert run_once(conn=object()) == 0
    assert len(store.fusion_rows) == 1


def test_unimplemented_policy_skipped(monkeypatch, caplog):
    store = FakeFusionStore()
    store.books = [_book(policy="AVERAGE")]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="SELL", sort_order=1),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    with caplog.at_level("INFO"):
        inserted = run_once(conn=object())

    assert inserted == 0
    assert store.fusion_rows == []
    assert any("AVERAGE" in rec.message and "skip" in rec.message.lower() for rec in caplog.records)


def test_weighted_score_buy_sell_flat():
    assert weighted_score([_sig(strategy_id=10, side="BUY", sort_order=0) | {"weight": 2}]) == 2
    assert weighted_score([_sig(strategy_id=10, side="SELL", sort_order=0) | {"weight": 3}]) == -3
    assert weighted_score([_sig(strategy_id=10, side="FLAT", sort_order=0) | {"weight": 9}]) == 0
    assert pick_weight_side(2, threshold=0) == "BUY"
    assert pick_weight_side(-2, threshold=0) == "SELL"
    assert pick_weight_side(0, threshold=0) is None


def test_run_once_weight_same_direction_writes(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="WEIGHT")]
    store.members = [
        _member(strategy_id=10, sort_order=0, weight=1),
        _member(strategy_id=20, sort_order=1, weight=2),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="BUY", sort_order=1),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 1
    row = store.fusion_rows[0]
    assert row["book_id"] == 1
    assert row["strategy_id"] is None
    assert row["side"] == "BUY"
    assert row["instrument_id"] == "BTCUSDT"
    assert row["bar_time"] == BAR_T
    assert row["payload"]["source"] == "FUSION"
    assert row["payload"]["fusionPolicy"] == "WEIGHT"
    assert row["payload"]["score"] == 3
    assert row["payload"]["bookPublicId"] == str(BOOK_PUB)


def test_run_once_weight_canceling_skips_write(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="WEIGHT")]
    store.members = [
        _member(strategy_id=10, sort_order=0, weight=1),
        _member(strategy_id=20, sort_order=1, weight=1),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="SELL", sort_order=1),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 0
    assert store.fusion_rows == []


def test_count_votes_ignores_flat():
    buy, sell = count_votes(
        [
            _sig(strategy_id=10, side="BUY", sort_order=0),
            _sig(strategy_id=20, side="FLAT", sort_order=1),
            _sig(strategy_id=30, side="SELL", sort_order=2),
            _sig(strategy_id=40, side="SELL", sort_order=3),
        ]
    )
    assert buy == 1
    assert sell == 2


def test_pick_vote_side_majority_and_tie():
    assert pick_vote_side(2, 1) == "BUY"
    assert pick_vote_side(1, 3) == "SELL"
    assert pick_vote_side(1, 1) is None
    assert pick_vote_side(0, 0) is None


def test_pick_unanimous_side_same_or_conflict():
    same_buy = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="FLAT", sort_order=1),
        _sig(strategy_id=30, side="BUY", sort_order=2),
    ]
    conflict = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="SELL", sort_order=1),
    ]
    all_flat = [_sig(strategy_id=10, side="FLAT", sort_order=0)]
    assert pick_unanimous_side(same_buy) == "BUY"
    assert pick_unanimous_side(conflict) is None
    assert pick_unanimous_side(all_flat) is None
    assert pick_unanimous_side([_sig(strategy_id=10, side="SELL", sort_order=0)]) == "SELL"


def test_run_once_vote_majority_writes(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="VOTE")]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
        _member(strategy_id=30, sort_order=2),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="BUY", sort_order=1),
        _sig(strategy_id=30, side="SELL", sort_order=2),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 1
    row = store.fusion_rows[0]
    assert row["book_id"] == 1
    assert row["strategy_id"] is None
    assert row["side"] == "BUY"
    assert row["instrument_id"] == "BTCUSDT"
    assert row["bar_time"] == BAR_T
    assert row["payload"]["source"] == "FUSION"
    assert row["payload"]["fusionPolicy"] == "VOTE"
    assert row["payload"]["buyVotes"] == 2
    assert row["payload"]["sellVotes"] == 1
    assert row["payload"]["bookPublicId"] == str(BOOK_PUB)


def test_run_once_vote_tie_skips_write(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="VOTE")]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
        _member(strategy_id=30, sort_order=2),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="SELL", sort_order=1),
        _sig(strategy_id=30, side="FLAT", sort_order=2),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 0
    assert store.fusion_rows == []


def test_run_once_conflict_drop_same_direction_writes(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="CONFLICT_DROP")]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
        _member(strategy_id=30, sort_order=2),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="SELL", sort_order=0),
        _sig(strategy_id=20, side="FLAT", sort_order=1),
        _sig(strategy_id=30, side="SELL", sort_order=2),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 1
    row = store.fusion_rows[0]
    assert row["book_id"] == 1
    assert row["strategy_id"] is None
    assert row["side"] == "SELL"
    assert row["payload"]["source"] == "FUSION"
    assert row["payload"]["fusionPolicy"] == "CONFLICT_DROP"
    assert row["payload"]["bookPublicId"] == str(BOOK_PUB)


def test_run_once_conflict_drop_mixed_skips_write(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="CONFLICT_DROP")]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="SELL", sort_order=1),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 0
    assert store.fusion_rows == []


def test_run_once_same_direction_sum_writes(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="SAME_DIRECTION_SUM")]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="BUY", sort_order=1),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 1
    row = store.fusion_rows[0]
    assert row["book_id"] == 1
    assert row["strategy_id"] is None
    assert row["side"] == "BUY"
    assert row["payload"]["source"] == "FUSION"
    assert row["payload"]["fusionPolicy"] == "SAME_DIRECTION_SUM"
    assert row["payload"]["bookPublicId"] == str(BOOK_PUB)


def test_run_once_same_direction_sum_mixed_skips_write(monkeypatch):
    store = FakeFusionStore()
    store.books = [_book(policy="SAME_DIRECTION_SUM")]
    store.members = [
        _member(strategy_id=10, sort_order=0),
        _member(strategy_id=20, sort_order=1),
    ]
    store.member_signals = [
        _sig(strategy_id=10, side="BUY", sort_order=0),
        _sig(strategy_id=20, side="SELL", sort_order=1),
    ]
    monkeypatch.setattr("tradepulse_runtime.fusion_engine.engine.db", store)

    inserted = run_once(conn=object())

    assert inserted == 0
    assert store.fusion_rows == []
