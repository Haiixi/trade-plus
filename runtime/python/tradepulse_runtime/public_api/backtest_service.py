"""Backtest job reads mirroring ``BacktestService``."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.marketdata_service import iso_instant, money_text
from tradepulse_runtime.public_api.spring_binding import parse_spring_uuid
from tradepulse_runtime.public_api.store import SqlAuthStore


class BacktestService:
    def __init__(self, store: SqlAuthStore) -> None:
        self._store = store

    def list(self, user_id: int, status: str | None) -> dict[str, Any]:
        normalized = status.strip().upper() if status and status.strip() else None
        rows = self._store.list_backtest_jobs(user_id, normalized)
        return {"items": [_response(row) for row in rows]}

    def get(self, user_id: int, public_id: str) -> dict[str, Any]:
        row = self._store.find_backtest_job(user_id, _parse_public_id(public_id))
        if row is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Backtest job not found")
        return _response(row)


def _parse_public_id(raw: str) -> UUID:
    try:
        return parse_spring_uuid(raw.strip())
    except ValueError as ex:
        raise ApiError(ErrorCode.VALIDATION_ERROR, 400, "publicId must be a UUID") from ex


def _optional_instant(value: datetime | None) -> str | None:
    return iso_instant(value) if value is not None else None


def _response(row: dict) -> dict[str, Any]:
    return {
        "publicId": str(row["public_id"]),
        "strategyPublicId": (
            str(row["strategy_public_id"]) if row["strategy_public_id"] is not None else None
        ),
        "instrumentId": row["instrument_id"],
        "interval": row["interval"],
        "startTime": iso_instant(row["start_time"]),
        "endTime": iso_instant(row["end_time"]),
        "initialCash": money_text(row["initial_cash"]),
        "allowGaps": row["allow_gaps"],
        "followLive": row["follow_live"],
        "status": row["status"],
        "paramsHash": row["params_hash"],
        "dataAsOf": _optional_instant(row["data_as_of"]),
        "barCount": row["bar_count"],
        "errorMessage": row["error_message"],
        "createdAt": iso_instant(row["created_at"]),
        "updatedAt": iso_instant(row["updated_at"]),
    }
