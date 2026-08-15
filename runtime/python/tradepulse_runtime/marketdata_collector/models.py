from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any


@dataclass(frozen=True)
class Candle:
    symbol: str
    interval: str
    open_time: str
    open: str
    high: str
    low: str
    close: str
    volume: str
    transport: str

    @property
    def key(self) -> tuple[str, str, str]:
        return self.symbol, self.interval, self.open_time

    @property
    def open_time_ms(self) -> int:
        parsed = datetime.fromisoformat(self.open_time.replace("Z", "+00:00"))
        return int(parsed.timestamp() * 1000)

    def to_payload(self) -> dict[str, str]:
        return {
            "symbol": self.symbol,
            "interval": self.interval,
            "openTime": self.open_time,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "transport": self.transport,
        }

    @classmethod
    def from_rest_row(cls, symbol: str, interval: str, row: list[Any]) -> "Candle":
        if len(row) < 7:
            raise ValueError("Binance kline row has fewer than 7 fields")
        return cls._create(symbol, interval, int(row[0]), row[1], row[2], row[3], row[4], row[5], "REST")

    @classmethod
    def from_ws_kline(cls, kline: dict[str, Any]) -> "Candle":
        if not kline.get("x"):
            raise ValueError("WebSocket kline is not closed")
        return cls._create(
            str(kline["s"]),
            str(kline["i"]),
            int(kline["t"]),
            kline["o"],
            kline["h"],
            kline["l"],
            kline["c"],
            kline["v"],
            "WS",
        )

    @classmethod
    def from_okx_row(cls, symbol: str, interval: str, row: list[Any], transport: str) -> "Candle":
        if len(row) < 9:
            raise ValueError("OKX kline row has fewer than 9 fields")
        if str(row[8]) != "1":
            raise ValueError("OKX kline is not closed")
        return cls._create(
            symbol,
            interval,
            int(row[0]),
            row[1],
            row[2],
            row[3],
            row[4],
            row[5],
            transport,
        )

    @classmethod
    def _create(
        cls,
        symbol: str,
        interval: str,
        open_time_ms: int,
        open_value: Any,
        high: Any,
        low: Any,
        close: Any,
        volume: Any,
        transport: str,
    ) -> "Candle":
        if interval != "5m":
            raise ValueError("Binance futures collector only accepts 5m klines")
        values = tuple(str(value) for value in (open_value, high, low, close, volume))
        try:
            decimals = tuple(Decimal(value) for value in values)
        except InvalidOperation as exc:
            raise ValueError("Binance kline contains an invalid decimal") from exc
        if not all(value.is_finite() for value in decimals):
            raise ValueError("Binance kline contains a non-finite decimal")
        open_time = datetime.fromtimestamp(open_time_ms / 1000, timezone.utc)
        if open_time.minute % 5 != 0 or open_time.second != 0 or open_time.microsecond != 0:
            raise ValueError("Binance 5m kline is not aligned to a UTC 5-minute boundary")
        return cls(
            symbol=symbol.upper(),
            interval=interval,
            open_time=open_time.isoformat().replace("+00:00", "Z"),
            open=values[0],
            high=values[1],
            low=values[2],
            close=values[3],
            volume=values[4],
            transport=transport,
        )
