"""Strategy reads mirroring ``com.tradepulse.strategy.service.StrategyService``."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.marketdata_service import iso_instant
from tradepulse_runtime.public_api.spring_binding import parse_spring_uuid
from tradepulse_runtime.public_api.store import SqlAuthStore


class StrategyService:
    def __init__(self, store: SqlAuthStore) -> None:
        self._store = store

    def list(self, user_id: int) -> dict[str, Any]:
        strategies = self._store.list_strategies(user_id)
        versions = self._store.latest_strategy_versions(
            [strategy["id"] for strategy in strategies]
        )
        items = []
        for strategy in strategies:
            version = versions.get(strategy["id"])
            if version is None:
                raise ApiError(ErrorCode.NOT_FOUND, 404, "Strategy version not found")
            items.append(_summary(strategy, version))
        return {"items": items}

    def get(self, user_id: int, public_id: str) -> dict[str, Any]:
        strategy = self._store.find_strategy_by_public_id(_parse_public_id(public_id))
        if strategy is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Strategy not found")
        if strategy["user_id"] != user_id:
            raise ApiError(ErrorCode.FORBIDDEN, 403, "Strategy access denied")

        version = self._store.latest_strategy_versions([strategy["id"]]).get(strategy["id"])
        if version is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Strategy version not found")
        subscriptions = self._store.list_subscriptions_for_strategy(strategy["id"])
        return _detail(strategy, version, subscriptions)


def _parse_public_id(raw: str) -> UUID:
    try:
        return parse_spring_uuid(raw)
    except ValueError as ex:
        raise ApiError(ErrorCode.NOT_FOUND, 404, "Strategy not found") from ex


def _common(strategy: dict) -> dict[str, Any]:
    return {
        "publicId": str(strategy["public_id"]),
        "name": strategy["name"],
        "assetClass": strategy["asset_class"],
        "instrumentId": strategy["instrument_id"],
        "interval": strategy["interval"],
        "status": strategy["status"],
        "errorCount": strategy["error_count"],
        "lastError": strategy["last_error"],
    }


def _summary(strategy: dict, version: dict) -> dict[str, Any]:
    return {
        **_common(strategy),
        "latestVersion": {
            "versionNo": version["version_no"],
            "dialect": version["dialect"],
            "transpileStatus": version["transpile_status"],
            "transpileError": version["transpile_error"],
            "createdAt": iso_instant(version["created_at"]),
        },
        "createdAt": iso_instant(strategy["created_at"]),
        "updatedAt": iso_instant(strategy["updated_at"]),
    }


def _detail(strategy: dict, version: dict, subscriptions: list[dict]) -> dict[str, Any]:
    return {
        **_common(strategy),
        "latestVersion": {
            "versionNo": version["version_no"],
            "dialect": version["dialect"],
            "sourceText": version["source_text"],
            "executableSource": version["executable_source"],
            "transpileStatus": version["transpile_status"],
            "transpileError": version["transpile_error"],
            "createdAt": iso_instant(version["created_at"]),
        },
        "execution": _execution(strategy.get("execution_json")),
        "subscriptions": [
            {
                "publicId": str(subscription["public_id"]),
                "instrumentId": subscription["instrument_id"],
                "interval": subscription["interval"],
                "status": subscription["status"],
                "execution": _execution(subscription.get("execution_json")),
            }
            for subscription in subscriptions
        ],
        "createdAt": iso_instant(strategy["created_at"]),
        "updatedAt": iso_instant(strategy["updated_at"]),
    }


def _execution(raw: Any) -> dict[str, Any]:
    """``ExecutionConfigResponse.fromJson`` including its OFF short-circuit."""
    if not raw:
        return {"mode": "OFF", "accountPublicId": None, "qty": None, "connectionPublicId": None}
    mode_raw = raw.get("mode")
    mode = "OFF" if mode_raw is None else str(mode_raw)
    if mode.upper() == "OFF":
        return {"mode": "OFF", "accountPublicId": None, "qty": None, "connectionPublicId": None}
    return {
        "mode": mode.upper(),
        "accountPublicId": _uuid_text(raw.get("accountPublicId")),
        "qty": None if raw.get("qty") is None else str(raw["qty"]),
        "connectionPublicId": _uuid_text(raw.get("connectionPublicId")),
    }


def _uuid_text(raw: Any) -> str | None:
    if raw is None or not str(raw).strip():
        return None
    return str(UUID(str(raw)))