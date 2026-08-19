"""Public transpile entrypoints."""

from __future__ import annotations

from tradepulse_runtime.transpile.aiscript import TranspileError, transpile_aiscript
from tradepulse_runtime.transpile.pine_subset import transpile_pine

SUPPORTED = frozenset({"PYTHON", "PINE_LIKE", "PINE_SCRIPT", "AISCRIPT"})


def transpile(dialect: str, source_text: str) -> str:
    d = (dialect or "").strip().upper()
    if d not in SUPPORTED:
        raise TranspileError(f"unsupported: dialect={dialect!r}")
    if d == "PYTHON":
        src = source_text or ""
        if "def on_bar" not in src:
            raise TranspileError("PYTHON source must define on_bar")
        return src
    if d in {"PINE_LIKE", "PINE_SCRIPT"}:
        return transpile_pine(source_text)
    if d == "AISCRIPT":
        return transpile_aiscript(source_text)
    raise TranspileError(f"unsupported: dialect={dialect!r}")
