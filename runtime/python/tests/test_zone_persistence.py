"""Zone snapshot persistence helpers (B06/B16): deterministic public IDs."""

from __future__ import annotations

from uuid import UUID

from tradepulse_runtime.strategy_runner import engine


def _zone() -> dict:
    return {
        "zone_type": "ORDER_BLOCK",
        "direction": "BULL",
        "top": 105.5,
        "bottom": 100.25,
        "anchor_time": "2026-01-01T00:05:00Z",
        "confirmed_at": "2026-01-01T00:15:00Z",
        "status": "ACTIVE",
        "source": "SMC",
        "strength": 0.8,
        "meta": {"eventKind": "bos"},
        "anchor_index": 3,
        "confirm_index": 5,
        "expires_index": 149,
        "expires_at": "2026-01-01T12:15:00Z",
        "invalidated_at": None,
    }


def test_zone_row_public_id_is_deterministic() -> None:
    first = engine._zone_row("BINANCE:SPOT:BTCUSDT", "5m", _zone())
    second = engine._zone_row("BINANCE:SPOT:BTCUSDT", "5m", _zone())
    assert first["public_id"] == second["public_id"]
    assert UUID(first["public_id"])
    assert first["zone_type"] == "ORDER_BLOCK"
    assert first["direction"] == "BULL"
    assert first["top"] == 105.5
    assert first["expires_at"] == "2026-01-01T12:15:00Z"
    assert first["meta"]["zoneKey"] == first["public_id"]


def test_zone_public_id_changes_with_anchor() -> None:
    first = engine._zone_public_id("BINANCE:SPOT:BTCUSDT", "5m", _zone())
    changed = _zone()
    changed["anchor_time"] = "2026-01-01T00:10:00Z"
    second = engine._zone_public_id("BINANCE:SPOT:BTCUSDT", "5m", changed)
    assert first != second


def test_signal_zone_id_prefers_persisted_map_and_falls_back() -> None:
    zone = _zone()
    public_id = engine._zone_public_id("BINANCE:SPOT:BTCUSDT", "5m", zone)
    payload = {
        "zone_type": "ORDER_BLOCK",
        "zone_anchor_time": zone["anchor_time"],
    }
    zone_ids = {("ORDER_BLOCK", zone["anchor_time"]): public_id}
    assert (
        engine._signal_zone_id(
            payload, zone_ids, "BINANCE:SPOT:BTCUSDT", "5m"
        )
        == public_id
    )
    missing = dict(payload)
    missing["zone_anchor_time"] = "2026-01-01T00:20:00Z"
    fallback = engine._signal_zone_id(
        missing, zone_ids, "BINANCE:SPOT:BTCUSDT", "5m"
    )
    assert fallback is not None
    assert fallback != public_id


def test_attach_zone_payload_uses_persisted_uuid() -> None:
    public_id = engine._zone_public_id("BINANCE:SPOT:BTCUSDT", "5m", _zone())
    payload = {
        "zone_key": "BINANCE:SPOT:BTCUSDT|5m|ORDER_BLOCK|2026-01-01T00:05:00Z",
        "zone_type": "ORDER_BLOCK",
        "thesis": {"zone": {"type": "ORDER_BLOCK"}},
    }
    attached = engine._attach_zone_payload(payload, public_id)
    assert attached["zone_id"] == public_id
    assert attached["zone_key"] == public_id
    assert attached["zone_natural_key"].startswith("BINANCE:SPOT:BTCUSDT|5m")
    assert attached["thesis"]["zone"]["zoneKey"] == public_id
    # 没有区域时保持 payload 原样（不写空字段）。
    untouched = {"zone_type": "ORDER_BLOCK"}
    assert engine._attach_zone_payload(untouched, None) == {"zone_type": "ORDER_BLOCK"}
