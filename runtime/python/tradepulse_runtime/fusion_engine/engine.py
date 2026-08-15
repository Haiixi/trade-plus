"""Scan StrategyBooks and write PRIORITY fusion signals."""

from __future__ import annotations

import logging
import os
from collections import defaultdict
from typing import Any

from tradepulse_runtime.fusion_engine import db
from tradepulse_runtime.fusion_engine.policy import pick_priority_winner

logger = logging.getLogger(__name__)

PRIORITY = "PRIORITY"
SUPPORTED_POLICIES = frozenset({PRIORITY})


def _env_lookback() -> str:
    return os.environ.get("FUSION_LOOKBACK", "1 hour")


def _env_runner_id() -> str:
    return os.environ.get("RUNNER_ID", "fusion-1")


def _group_key(row: dict[str, Any]) -> tuple[str, str, Any]:
    return (str(row["instrument_id"]), str(row["interval"]), row["bar_time"])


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


def run_once(
    conn: Any,
    *,
    lookback: str | None = None,
    runner_id: str | None = None,
) -> int:
    """Fuse all books once. Returns the number of newly inserted fusion signals."""
    lookback = lookback if lookback is not None else _env_lookback()
    runner_id = runner_id if runner_id is not None else _env_runner_id()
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
        signals = db.list_member_signals(conn, strategy_ids, lookback)
        for sig in signals:
            sid = int(sig["strategy_id"])
            if "sort_order" not in sig or sig["sort_order"] is None:
                sig["sort_order"] = sort_by_strategy.get(sid, 0)

        grouped: dict[tuple[str, str, Any], list[dict[str, Any]]] = defaultdict(list)
        for sig in signals:
            grouped[_group_key(sig)].append(sig)

        for (instrument_id, interval, bar_time), group in grouped.items():
            winner = pick_priority_winner(group)
            if winner is None:
                continue
            row = {
                "strategy_id": None,
                "book_id": int(book["id"]),
                "instrument_id": instrument_id,
                "interval": interval,
                "side": str(winner["side"]).upper(),
                "strength": winner.get("strength"),
                "bar_time": bar_time,
                "payload": _fusion_payload(book, winner),
                "runner_id": runner_id,
            }
            if db.insert_fusion_signal(conn, row):
                inserted += 1
                logger.info(
                    "fusion book id=%s %s %s %s → %s winning_strategy=%s",
                    book.get("id"),
                    instrument_id,
                    interval,
                    bar_time,
                    row["side"],
                    winner["strategy_id"],
                )

    return inserted
