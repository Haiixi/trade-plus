"""ChartSpec v2 and strategy action contract shared by quant engines."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

CONTRACT_VERSION = "2"

ActionType = Literal["OPEN_LONG", "CLOSE_LONG", "OPEN_SHORT", "CLOSE_SHORT"]
SeriesType = Literal["line", "histogram"]


def _num(value: float | int) -> str:
    """Stable string form for prices/indicator values (no float noise)."""
    return format(float(value), ".10g")


@dataclass(frozen=True)
class Action:
    open_time: str
    action: ActionType
    price: float
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "openTime": self.open_time,
            "action": self.action,
            "price": _num(self.price),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class Marker:
    open_time: str
    key: str
    text: str
    shape: str = "circle"
    location: str = "above"
    color: str | None = None
    size: str = "small"

    def to_dict(self) -> dict[str, Any]:
        return {
            "openTime": self.open_time,
            "key": self.key,
            "text": self.text,
            "shape": self.shape,
            "location": self.location,
            "color": self.color,
            "size": self.size,
        }


@dataclass
class Band:
    key: str
    start_time: str
    end_time: str
    top: float
    bottom: float
    color: str | None = None
    opacity: float = 0.15
    border: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "from": self.start_time,
            "to": self.end_time,
            "top": _num(self.top),
            "bottom": _num(self.bottom),
            "color": self.color,
            "opacity": self.opacity,
            "border": self.border,
        }


@dataclass
class Level:
    key: str
    value: float
    start_time: str
    end_time: str
    style: str = "solid"
    color: str | None = None
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "value": _num(self.value),
            "from": self.start_time,
            "to": self.end_time,
            "style": self.style,
            "color": self.color,
            "label": self.label,
        }


@dataclass(frozen=True)
class SeriesPoint:
    open_time: str
    value: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "openTime": self.open_time,
            "value": None if self.value is None else _num(self.value),
        }


@dataclass
class Series:
    key: str
    kind: SeriesType = "line"
    color: str | None = None
    points: list[SeriesPoint] = field(default_factory=list)

    def add(self, open_time: str, value: float | None) -> None:
        self.points.append(SeriesPoint(open_time=open_time, value=value))

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "type": self.kind,
            "color": self.color,
            "points": [p.to_dict() for p in self.points],
        }


@dataclass
class ChartSpec:
    series: list[Series] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    bands: list[Band] = field(default_factory=list)
    levels: list[Level] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def series_by_key(self, key: str) -> Series | None:
        return next((s for s in self.series if s.key == key), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contractVersion": CONTRACT_VERSION,
            "series": [s.to_dict() for s in self.series],
            "markers": [m.to_dict() for m in self.markers],
            "bands": [b.to_dict() for b in self.bands],
            "levels": [item.to_dict() for item in self.levels],
            "actions": [a.to_dict() for a in self.actions],
            "alerts": list(self.alerts),
            "meta": dict(self.meta),
        }