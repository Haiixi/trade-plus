"""Scan StrategyBooks and write fusion signals for supported policies."""

from __future__ import annotations

import logging
import os
from collections import defaultdict
from decimal import Decimal
from typing import Any

from tradepulse_runtime.fusion_engine import db
from tradepulse_runtime.fusion_engine.policy import (
    count_votes,
    pick_priority_winner,
    pick_unanimous_side,
    pick_vote_side,
    pick_weight_side,
    weighted_score,
)

logger = logging.getLogger(__name__)

PRIORITY = "PRIORITY"
WEIGHT = "WEIGHT"
VOTE = "VOTE"
CONFLICT_DROP = "CONFLICT_DROP"
SAME_DIRECTION_SUM = "SAME_DIRECTION_SUM"
SUPPORTED_POLICIES = frozenset({PRIORITY, WEIGHT, VOTE, CONFLICT_DROP, SAME_DIRECTION_SUM})


def _env_lookback() -> str:
    return os.environ.get("FUSION_LOOKBACK", "1 hour")


def _env_runner_id() -> str:
    return os.environ.get("RUNNER_ID", "fusion-1")


def _env_weight_threshold() -> float:
    raw = os.environ.get("FUSION_WEIGHT_THRESHOLD")
    if raw is None or raw == "":
        return 0.0
    return float(raw)


def _group_key(row: dict[str, Any]) -> tuple[str, str, Any]:
    return (str(row["instrument_id"]), str(row["interval"]), row["bar_time"])


def _json_score(score: Decimal) -> int | float:
    as_int = int(score)
    if score == as_int:
        return as_int
    return float(score)


def _fusion_payload(book: dict[str, Any], winner: dict[str, Any]) -> dict[str, Any]:
    base = dict(winner.get("payload") or {})
    public_id = book.get("public_id")
    winning_pub = winner.get("strategy_public_id")
    base.update(
        {
            "source": "FUSION",
            "fusionPolicy": PRIORITY,
            "bookPublicId": str(public_id) if public_id is not None else None,
            "winningStrategyId": int(winner["strategy_id"]),
            "winningStrategyPublicId": str(winning_pub) if winning_pub is not None else None,
        }
    )
    return base


def _weight_payload(book: dict[str, Any], score: Decimal) -> dict[str, Any]:
    public_id = book.get("public_id")
    return {
        "source": "FUSION",
        "fusionPolicy": WEIGHT,
        "bookPublicId": str(public_id) if public_id is not None else None,
        "score": _json_score(score),
    }


def _vote_payload(book: dict[str, Any], buy_votes: int, sell_votes: int) -> dict[str, Any]:
    public_id = book.get("public_id")
    return {
        "source": "FUSION",
        "fusionPolicy": VOTE,
        "bookPublicId": str(public_id) if public_id is not None else None,
        "buyVotes": buy_votes,
        "sellVotes": sell_votes,
    }


def _unanimous_payload(book: dict[str, Any], policy: str) -> dict[str, Any]:
    public_id = book.get("public_id")
    return {
        "source": "FUSION",
        "fusionPolicy": policy,
        "bookPublicId": str(public_id) if public_id is not None else None,
    }


def _annotate_member_fields(
    signals: list[dict[str, Any]],
    sort_by_strategy: dict[int, int],
    weight_by_strategy: dict[int, Any],
) -> None:
    for sig in signals:
        sid = int(sig["strategy_id"])
        if "sort_order" not in sig or sig["sort_order"] is None:
            sig["sort_order"] = sort_by_strategy.get(sid, 0)
        if "weight" not in sig or sig["weight"] is None:
            sig["weight"] = weight_by_strategy.get(sid, 1)


def run_once(
    conn: Any,
    *,
    lookback: str | None = None,
    runner_id: str | None = None,
) -> int:
    """Fuse all books once. Returns the number of newly inserted fusion signals."""
    lookback = lookback if lookback is not None else _env_lookback()
    runner_id = runner_id if runner_id is not None else _env_runner_id()
    threshold = _env_weight_threshold()
    inserted = 0

    for book in db.list_books(conn):
        policy = str(book.get("fusion_policy") or "").upper()
        if policy not in SUPPORTED_POLICIES:
            logger.info(
                "skip book id=%s public_id=%s: fusion policy %s not implemented",
                book.get("id"),
                book.get("public_id"),
                policy or "?",
            )
            continue

        members = db.list_members(conn, int(book["id"]))
        if not members:
            logger.debug("skip book id=%s: no members", book.get("id"))
            continue

        strategy_ids = [int(m["strategy_id"]) for m in members]
        sort_by_strategy = {int(m["strategy_id"]): int(m["sort_order"]) for m in members}
        weight_by_strategy = {int(m["strategy_id"]): m.get("weight", 1) for m in members}
        signals = db.list_member_signals(conn, strategy_ids, lookback)
        _annotate_member_fields(signals, sort_by_strategy, weight_by_strategy)

        grouped: dict[tuple[str, str, Any], list[dict[str, Any]]] = defaultdict(list)
        for sig in signals:
            grouped[_group_key(sig)].append(sig)

        for (instrument_id, interval, bar_time), group in grouped.items():
            if policy == WEIGHT:
                score = weighted_score(group)
                side = pick_weight_side(score, threshold)
                if side is None:
                    continue
                payload = _weight_payload(book, score)
                strength = None
                log_extra = f"score={score}"
            elif policy == VOTE:
                buy_votes, sell_votes = count_votes(group)
                side = pick_vote_side(buy_votes, sell_votes)
                if side is None:
                    continue
                payload = _vote_payload(book, buy_votes, sell_votes)
                strength = None
                log_extra = f"buy={buy_votes} sell={sell_votes}"
            elif policy in {CONFLICT_DROP, SAME_DIRECTION_SUM}:
                side = pick_unanimous_side(group)
                if side is None:
                    continue
                payload = _unanimous_payload(book, policy)
                strength = None
                log_extra = f"side={side}"
            else:
                winner = pick_priority_winner(group)
                if winner is None:
                    continue
                side = str(winner["side"]).upper()
                payload = _fusion_payload(book, winner)
                strength = winner.get("strength")
                log_extra = f"winning_strategy={winner['strategy_id']}"

            row = {
                "strategy_id": None,
                "book_id": int(book["id"]),
                "instrument_id": instrument_id,
                "interval": interval,
                "side": side,
                "strength": strength,
                "bar_time": bar_time,
                "payload": payload,
                "runner_id": runner_id,
            }
            if db.insert_fusion_signal(conn, row):
                inserted += 1
                logger.info(
                    "fusion book id=%s %s %s %s → %s %s",
                    book.get("id"),
                    instrument_id,
                    interval,
                    bar_time,
                    row["side"],
                    log_extra,
                )

    return inserted
