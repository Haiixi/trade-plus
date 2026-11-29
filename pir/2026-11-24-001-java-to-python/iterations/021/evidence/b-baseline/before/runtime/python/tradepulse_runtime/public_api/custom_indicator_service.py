"""Custom-indicator reads mirroring ``CustomIndicatorService``."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.marketdata_service import iso_instant
from tradepulse_runtime.public_api.store import SqlAuthStore


class CustomIndicatorService:
    def __init__(self, store: SqlAuthStore) -> None:
        self._store = store

    def list(self, user_id: int) -> list[dict[str, Any]]:
        return [
            _response(row) for row in self._store.list_custom_indicators(user_id)
        ]

    def get(self, user_id: int, public_id: UUID) -> dict[str, Any]:
        row = self._store.find_custom_indicator(user_id, public_id)
        if row is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Indicator not found")
        return _response(row)


def _response(row: dict) -> dict[str, Any]:
    return {
        "publicId": str(row["public_id"]),
        "name": row["name"],
        "description": row["description"],
        "overlay": row["overlay"],
        "warmup": row["warmup"],
        "params": row["params_schema"],
        "series": row["series"],
        "status": row["status"],
        "lastError": row["last_error"],
        "sourceText": row["source_text"],
        "createdAt": iso_instant(row["created_at"]),
        "updatedAt": iso_instant(row["updated_at"]),
    }