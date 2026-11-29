"""Watchlist use cases mirroring ``com.tradepulse.watchlist.service.WatchlistService``."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.marketdata_service import (
    DAILY_INTERVAL,
    change_pct,
    iso_instant,
    money_text,
)
from tradepulse_runtime.public_api.spring_binding import parse_java_long
from tradepulse_runtime.public_api.store import DuplicateWatchlistGroup, SqlAuthStore

DEFAULT_GROUP_NAME = "默认"


class WatchlistService:
    def __init__(self, store: SqlAuthStore) -> None:
        self._store = store

    def list_groups(self, user_id: int) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        self._store.ensure_watchlist_group(user_id, DEFAULT_GROUP_NAME, now)
        rows = self._store.list_watchlist_groups(user_id)
        return {"items": [_group_response(row) for row in rows]}

    def create_group(self, user_id: int, name: str, sort_order: int | None) -> dict[str, Any]:
        row = self._insert_group(user_id, name, 0 if sort_order is None else sort_order)
        return _group_response(row)

    def update_group(
        self, user_id: int, group_id: str, name: str | None, sort_order: int | None
    ) -> dict[str, Any]:
        group = self._require_group(user_id, group_id)
        new_name = group["name"] if name is None else name
        if name is not None and new_name != group["name"]:
            if group["name"] == DEFAULT_GROUP_NAME:
                raise ApiError(
                    ErrorCode.DEFAULT_GROUP_IMMUTABLE,
                    400,
                    "Default watchlist group cannot be renamed",
                )
            if self._name_taken(user_id, new_name):
                raise _group_name_taken()
        new_sort = group["sort_order"] if sort_order is None else sort_order
        try:
            row = self._store.update_watchlist_group(
                group["id"], new_name, new_sort, datetime.now(timezone.utc)
            )
        except DuplicateWatchlistGroup as ex:
            raise _group_name_taken() from ex
        return _group_response(row)

    def delete_group(self, user_id: int, group_id: str) -> None:
        group = self._require_group(user_id, group_id)
        if group["name"] == DEFAULT_GROUP_NAME:
            raise ApiError(
                ErrorCode.DEFAULT_GROUP_IMMUTABLE,
                400,
                "Default watchlist group cannot be deleted",
            )
        self._store.delete_watchlist_group(group["id"])

    def list_items(self, user_id: int, group_id: str) -> dict[str, Any]:
        group = self._require_group(user_id, group_id)
        items = self._store.list_watchlist_items(group["id"])
        if not items:
            return {"items": []}
        instrument_ids = list({item["instrument_id"] for item in items})
        instruments = self._store.find_instruments(instrument_ids)
        latest = self._store.latest_candles(instrument_ids, DAILY_INTERVAL)
        return {
            "items": [
                _item_response(
                    item,
                    instruments.get(item["instrument_id"]),
                    latest.get(item["instrument_id"]),
                )
                for item in items
            ]
        }

    def add_item(
        self, user_id: int, group_id: str, instrument_id: str
    ) -> tuple[bool, dict[str, Any]]:
        group = self._require_group(user_id, group_id)
        if not self._store.instrument_exists(instrument_id):
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Instrument not found")
        existing = self._store.find_watchlist_item(group["id"], instrument_id)
        if existing is not None:
            return False, self._item(existing)
        item = self._store.insert_watchlist_item(
            group["id"], instrument_id, datetime.now(timezone.utc)
        )
        return True, self._item(item)

    def remove_item(self, user_id: int, group_id: str, instrument_id: str) -> None:
        group = self._require_group(user_id, group_id)
        if self._store.find_watchlist_item(group["id"], instrument_id) is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Watchlist item not found")
        self._store.delete_watchlist_item(group["id"], instrument_id)

    def _insert_group(self, user_id: int, name: str, sort_order: int) -> dict[str, Any]:
        if self._name_taken(user_id, name):
            raise _group_name_taken()
        try:
            return self._store.insert_watchlist_group(
                user_id, name, sort_order, datetime.now(timezone.utc)
            )
        except DuplicateWatchlistGroup as ex:
            raise _group_name_taken() from ex

    def _name_taken(self, user_id: int, name: str) -> bool:
        return any(
            group["name"] == name for group in self._store.list_watchlist_groups(user_id)
        )

    def _require_group(self, user_id: int, group_id: str) -> dict:
        group = self._store.find_watchlist_group(user_id, _parse_group_id(group_id))
        if group is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Watchlist group not found")
        return group

    def _item(self, item: dict) -> dict[str, Any]:
        instrument = self._store.find_instruments([item["instrument_id"]]).get(
            item["instrument_id"]
        )
        latest = self._store.latest_candles([item["instrument_id"]], DAILY_INTERVAL).get(
            item["instrument_id"]
        )
        return _item_response(item, instrument, latest)


def _parse_group_id(raw: str) -> int:
    try:
        return parse_java_long(raw)
    except ValueError as ex:
        raise ApiError(ErrorCode.NOT_FOUND, 404, "Watchlist group not found") from ex


def _group_response(row: dict) -> dict[str, Any]:
    return {
        "groupId": str(row["id"]),
        "name": row["name"],
        "sortOrder": row["sort_order"],
        "createdAt": iso_instant(row["created_at"]),
        "updatedAt": iso_instant(row["updated_at"]),
    }


def _item_response(item: dict, instrument: dict | None, latest: dict | None) -> dict[str, Any]:
    last_price = change_pct_text = volume = as_of = None
    if latest is not None:
        last_price = money_text(latest["close"])
        volume = money_text(latest["volume"])
        change_pct_text = change_pct(latest)
        as_of = iso_instant(latest["as_of"])
    return {
        "instrumentId": item["instrument_id"],
        "symbol": instrument["symbol"] if instrument else None,
        "name": instrument["name"] if instrument else None,
        "assetClass": instrument["asset_class"] if instrument else None,
        "venue": instrument["venue"] if instrument else None,
        "addedAt": iso_instant(item["added_at"]),
        "lastPrice": last_price,
        "changePct": change_pct_text,
        "volume": volume,
        "asOf": as_of,
    }


def _group_name_taken() -> ApiError:
    return ApiError(ErrorCode.CONFLICT, 409, "Watchlist group name already exists")