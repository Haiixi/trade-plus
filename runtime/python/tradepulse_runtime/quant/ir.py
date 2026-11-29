"""Domain IR: engine selection plus a deliberately small parameter surface."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from tradepulse_runtime.quant.contract import ChartSpec

ENGINE_KINDS = frozenset(
    {
        "supertrend",
        "supertrend_strategy",
        "smc",
        "smc_indicator",
    }
)


class QuantEngine(Protocol):
    def on_bar(self, bar: dict[str, str]) -> None: ...

    def snapshot(self) -> ChartSpec: ...


@dataclass(frozen=True)
class EngineIR:
    kind: str
    params: dict[str, Any] = field(default_factory=dict)
    outputs: tuple[str, ...] = ()
    version: int = 1

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "EngineIR":
        kind = payload.get("kind")
        if not isinstance(kind, str) or kind not in ENGINE_KINDS:
            raise ValueError(f"unsupported engine kind: {kind!r}")
        params = payload.get("params", {})
        if not isinstance(params, dict):
            raise ValueError("params must be an object")
        outputs = payload.get("outputs", ())
        if not isinstance(outputs, (list, tuple)):
            raise ValueError("outputs must be an array")
        version = payload.get("version", 1)
        if not isinstance(version, int) or version < 1:
            raise ValueError("version must be a positive integer")
        return cls(
            kind=kind,
            params=dict(params),
            outputs=tuple(str(item) for item in outputs),
            version=version,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "params": dict(self.params),
            "outputs": list(self.outputs),
            "version": self.version,
        }


def build_engine(spec: EngineIR | dict[str, Any]) -> QuantEngine:
    ir = spec if isinstance(spec, EngineIR) else EngineIR.from_dict(spec)
    if ir.kind in {"supertrend", "supertrend_strategy"}:
        from tradepulse_runtime.quant.supertrend import SupertrendStrategy

        return SupertrendStrategy.from_params(ir.params)
    if ir.kind in {"smc", "smc_indicator"}:
        from tradepulse_runtime.quant.smc import SMCEngine

        return SMCEngine.from_params(ir.params)
    raise ValueError(f"unsupported engine kind: {ir.kind!r}")