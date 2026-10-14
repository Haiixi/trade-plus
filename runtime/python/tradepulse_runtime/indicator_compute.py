"""Validate and execute user-defined custom indicators.

Contract (see docs/superpowers/specs/2026-10-10-custom-indicators-design.md):

    META = {
        "overlay": False,           # optional, default False
        "warmup": 250,              # optional, default 250, max 5000
        "params": [{"key": "n", "type": "int", "default": 9, "min": 2, "max": 100}],
        "series": [{"key": "k", "type": "line", "color": "#f0b90b"}],
    }

    def compute(ctx): ...          # ctx = {"params": {...}, "bars": [...]}

Sandbox: whitelisted builtins + math module, no imports, wall-clock timeout via a
single-worker ThreadPoolExecutor (same trade-off as the strategy runner: the
runaway thread is abandoned, container limits are the backstop).
"""

from __future__ import annotations

import ast
import builtins as _builtins_module
import json
import math
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any

DEFAULT_TIMEOUT = float(os.environ.get("INDICATOR_EXEC_TIMEOUT", "5"))
DEFAULT_WARMUP = 250
MAX_WARMUP = 5000
MAX_PARAMS = 8
MAX_SERIES = 6
MAX_SOURCE_BYTES = 256 * 1024
MAX_DRY_RUN_BARS = 300

_ALLOWED_BUILTINS = frozenset(
    {
        "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter",
        "float", "int", "isinstance", "len", "list", "map", "max", "min", "pow",
        "range", "reversed", "round", "set", "sorted", "str", "sum", "tuple",
        "zip", "True", "False", "None",
    }
)

# User code may raise/catch standard exceptions; these are harmless in-namespace.
_ALLOWED_EXCEPTIONS = (
    ArithmeticError, Exception, IndexError, KeyError, LookupError, NameError,
    RuntimeError, TypeError, ValueError, ZeroDivisionError,
)

_ALLOWED_SERIES_TYPES = frozenset({"line", "histogram"})
_ALLOWED_PARAM_TYPES = frozenset({"int", "float"})
# 保留字：这些 query 名被 Java 控制器占用，参数不得使用（评审 P2）
_RESERVED_PARAM_KEYS = frozenset({"instrumentid", "interval", "limit"})
_MAX_VALUE_CHARS = 64


class IndicatorError(Exception):
    """Validation or execution failure with a user-facing message."""


# ---------------------------------------------------------------------------
# META extraction / structural validation


def _literal_meta(tree: ast.Module) -> dict[str, Any] | None:
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == "META":
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    raise IndicatorError("META must be a literal dict (no expressions)")
                if not isinstance(value, dict):
                    raise IndicatorError("META must be a dict literal")
                return value
    return None


def _validate_param_spec(spec: Any, index: int) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise IndicatorError(f"META params[{index}] must be an object")
    key = spec.get("key")
    if not isinstance(key, str) or not key or not key.replace("_", "").isalnum():
        raise IndicatorError(f"META params[{index}].key must be a simple identifier")
    if key.lower() in _RESERVED_PARAM_KEYS:
        raise IndicatorError(
            f"META params[{index}].key {key!r} is reserved (instrumentId/interval/limit)"
        )
    ptype = spec.get("type", "float")
    if ptype not in _ALLOWED_PARAM_TYPES:
        raise IndicatorError(f"META params[{index}].type must be int or float")
    default = spec.get("default", 0)
    if isinstance(default, bool) or not isinstance(default, (int, float)):
        raise IndicatorError(f"META params[{index}].default must be a number")
    out: dict[str, Any] = {"key": key, "type": ptype, "default": default}
    for opt in ("min", "max", "step"):
        if opt in spec:
            v = spec[opt]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise IndicatorError(f"META params[{index}].{opt} must be a number")
            out[opt] = v
    return out


def _validate_series_spec(spec: Any, index: int) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise IndicatorError(f"META series[{index}] must be an object")
    key = spec.get("key")
    if not isinstance(key, str) or not key or not key.replace("_", "").isalnum():
        raise IndicatorError(f"META series[{index}].key must be a simple identifier")
    stype = spec.get("type", "line")
    if stype not in _ALLOWED_SERIES_TYPES:
        raise IndicatorError(f"META series[{index}].type must be line or histogram")
    out: dict[str, Any] = {"key": key, "type": stype}
    color = spec.get("color")
    if color is not None:
        if not isinstance(color, str):
            raise IndicatorError(f"META series[{index}].color must be a string")
        out["color"] = color
    return out


def _validate_meta(meta: dict[str, Any]) -> dict[str, Any]:
    overlay = meta.get("overlay", False)
    if not isinstance(overlay, bool):
        raise IndicatorError("META overlay must be a boolean")

    warmup = meta.get("warmup", DEFAULT_WARMUP)
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise IndicatorError("META warmup must be a non-negative int")
    warmup = min(warmup, MAX_WARMUP)

    raw_params = meta.get("params", [])
    if not isinstance(raw_params, list) or len(raw_params) > MAX_PARAMS:
        raise IndicatorError(f"META params must be a list of at most {MAX_PARAMS}")
    params = [_validate_param_spec(s, i) for i, s in enumerate(raw_params)]

    raw_series = meta.get("series", [])
    if not isinstance(raw_series, list) or not (1 <= len(raw_series) <= MAX_SERIES):
        raise IndicatorError(f"META series must be a list of 1..{MAX_SERIES}")
    series = [_validate_series_spec(s, i) for i, s in enumerate(raw_series)]
    keys = [s["key"] for s in series]
    if len(set(keys)) != len(keys):
        raise IndicatorError("META series keys must be unique")

    return {"overlay": overlay, "warmup": warmup, "params": params, "series": series}


def _default_params(meta: dict[str, Any]) -> dict[str, float]:
    return {p["key"]: p["default"] for p in meta["params"]}


# ---------------------------------------------------------------------------
# Sandbox execution


def _restricted_namespace() -> dict[str, Any]:
    allowed: dict[str, Any] = {
        name: getattr(_builtins_module, name)
        for name in _ALLOWED_BUILTINS
        if hasattr(_builtins_module, name)
    }
    for exc in _ALLOWED_EXCEPTIONS:
        allowed[exc.__name__] = exc
    return {
        "__name__": "custom_indicator",
        "__builtins__": allowed,
        "math": math,
    }


def _reject_imports(tree: ast.Module) -> None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise IndicatorError("imports are not allowed in custom indicators")


def _reject_dunder_access(tree: ast.Module) -> None:
    """阻断对象图逃逸链（__class__/__base__/__subclasses__/__globals__ 等）。

    白名单里没有 getattr/type/eval，dunder 只能经 `.` 语法到达，AST 可穷举；
    顺带封死装饰器/元类滥用。合法指标代码不会用到双下划线属性。
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            raise IndicatorError(f"dunder attribute access not allowed: {node.attr}")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise IndicatorError(f"dunder name not allowed: {node.id}")


def _parse_and_guard(source: str) -> ast.Module:
    """compute 路径与 validate 路径共用的静态防护：语法 + 禁 import + 禁 dunder。"""
    if not isinstance(source, str) or not source.strip():
        raise IndicatorError("sourceText must not be empty")
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise IndicatorError("sourceText exceeds 256KB limit")
    try:
        tree = ast.parse(source)
    except SyntaxError as ex:
        raise IndicatorError(_format_error("syntax error", ex)) from ex
    except RecursionError as ex:
        raise IndicatorError("source too deeply nested") from ex
    _reject_imports(tree)
    _reject_dunder_access(tree)
    return tree


def _run_with_timeout(fn, *args, timeout: float = DEFAULT_TIMEOUT) -> Any:
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(fn, *args)
        try:
            return future.result(timeout=timeout)
        except FuturesTimeoutError as exc:
            # Do not wait for the runaway thread; container limits are the backstop.
            raise IndicatorError(f"indicator execution exceeded timeout of {timeout}s") from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _exec_and_call(source: str, namespace: dict[str, Any], ctx: dict[str, Any]) -> Any:
    exec(source, namespace)  # noqa: S102 — intentional sandbox eval of user indicator
    compute = namespace.get("compute")
    if not callable(compute):
        raise IndicatorError("indicator source must define compute(ctx)")
    return compute(ctx)


def _format_error(prefix: str, exc: BaseException) -> str:
    location = ""
    if isinstance(exc, SyntaxError) and exc.lineno is not None:
        location = f" (line {exc.lineno})"
    elif exc.__traceback__ is not None:
        frame = exc.__traceback__.tb_next  # skip the wrapper frame
        while frame is not None and frame.tb_next is not None:
            frame = frame.tb_next
        if frame is not None and frame.tb_lineno is not None:
            location = f" (line {frame.tb_lineno})"
    message = str(exc).strip() or exc.__class__.__name__
    return f"{prefix}{location}: {message}"[:1000]


# ---------------------------------------------------------------------------
# Synthetic dry-run bars


def _synthetic_bars(count: int) -> list[dict[str, str]]:
    rng = random.Random(42)
    price = 100.0
    bars: list[dict[str, str]] = []
    for i in range(count):
        drift = (i % 7 - 3) * 0.15
        price = max(1.0, price + rng.uniform(-1.5, 1.5) + drift)
        high = price + rng.uniform(0.05, 0.8)
        low = max(0.5, price - rng.uniform(0.05, 0.8))
        bars.append(
            {
                "openTime": f"2026-01-01T00:00:00Z+{i:04d}",
                "open": f"{price - drift:.6f}",
                "high": f"{high:.6f}",
                "low": f"{low:.6f}",
                "close": f"{price:.6f}",
                "volume": f"{rng.uniform(100, 10000):.6f}",
            }
        )
    return bars


# ---------------------------------------------------------------------------
# Output validation / normalization


def _normalize_points(
    raw: Any,
    bars: list[dict[str, str]],
    series_keys: set[str],
) -> list[dict[str, Any]]:
    if raw is None:
        raise IndicatorError("compute(ctx) returned None — expected a list of {openTime, values}")
    if not isinstance(raw, list):
        raise IndicatorError("compute(ctx) must return a list of {openTime, values}")
    if len(raw) > len(bars):
        raise IndicatorError(
            f"compute returned {len(raw)} points for {len(bars)} bars (duplicates or fabricated)"
        )
    valid_times = {b["openTime"]: idx for idx, b in enumerate(bars)}
    points: dict[str, dict[str, Any]] = {}
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise IndicatorError(f"points[{i}] must be an object with openTime/values")
        open_time = item.get("openTime")
        if open_time not in valid_times:
            raise IndicatorError(
                f"points[{i}].openTime must be copied from ctx bars (got {open_time!r})"
            )
        values_raw = item.get("values", {})
        if not isinstance(values_raw, dict):
            raise IndicatorError(f"points[{i}].values must be an object")
        values: dict[str, str] = {}
        for k, v in values_raw.items():
            if k not in series_keys:
                raise IndicatorError(
                    f"points[{i}].values has unknown series key {k!r} (declared: {sorted(series_keys)})"
                )
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, int):
                values[k] = str(v)
            elif isinstance(v, float):
                if not math.isfinite(v):
                    continue
                values[k] = repr(v)
            elif isinstance(v, str) and v != "":
                values[k] = v[:_MAX_VALUE_CHARS]
        # 同一 openTime 后点覆盖前点
        points[open_time] = {"openTime": open_time, "values": values}
    return [points[t] for t in sorted(points, key=lambda t: valid_times[t])]


# ---------------------------------------------------------------------------
# Public API


def validate_source(source: str) -> dict[str, Any]:
    """Structural validation + synthetic dry-run. Never raises; returns a result dict."""
    try:
        return _validate_source(source)
    except IndicatorError as ex:
        return {"status": "FAILED", "error": str(ex), "meta": None}
    except RecursionError:
        return {"status": "FAILED", "error": "indicator source hit recursion limit", "meta": None}


def _validate_source(source: str) -> dict[str, Any]:
    tree = _parse_and_guard(source)
    meta_raw = _literal_meta(tree)
    if meta_raw is None:
        raise IndicatorError("indicator source must assign a literal META dict")
    meta = _validate_meta(meta_raw)

    if not any(
        isinstance(node, ast.FunctionDef) and node.name == "compute" for node in tree.body
    ):
        raise IndicatorError("indicator source must define compute(ctx)")

    # Dry-run on synthetic bars with default params so runtime errors surface at save time.
    bars = _synthetic_bars(min(meta["warmup"] + 30, MAX_DRY_RUN_BARS))
    ctx = {"params": _default_params(meta), "bars": bars}
    namespace = _restricted_namespace()
    try:
        raw = _run_with_timeout(_exec_and_call, source, namespace, ctx, timeout=DEFAULT_TIMEOUT)
        _normalize_points(raw, bars, {s["key"] for s in meta["series"]})
    except IndicatorError:
        raise
    except BaseException as ex:  # noqa: BLE001 — user code can raise anything
        raise IndicatorError(_format_error("dry-run failed", ex)) from ex

    return {"status": "OK", "error": None, "meta": meta}


def compute_series(
    source: str,
    bars: list[dict[str, str]],
    params: dict[str, Any],
    limit: int | None,
    series_keys: set[str],
    timeout: float = DEFAULT_TIMEOUT,
) -> list[dict[str, Any]]:
    """Execute compute(ctx) over the given bars and return normalized points (tail-limited)."""
    _parse_and_guard(source)  # compute 直连路径同样过静态防护（评审 P0）
    if not bars:
        return []
    meta_ctx = {"params": params, "bars": bars}
    namespace = _restricted_namespace()
    try:
        raw = _run_with_timeout(_exec_and_call, source, namespace, meta_ctx, timeout=timeout)
        points = _normalize_points(raw, bars, series_keys)
    except IndicatorError:
        raise
    except BaseException as ex:  # noqa: BLE001
        raise IndicatorError(_format_error("compute failed", ex)) from ex

    if limit is not None and limit > 0 and len(points) > limit:
        points = points[-limit:]
    return points


# ---------------------------------------------------------------------------
# CLI fallback (mirrors tradepulse_runtime.transpile __main__)


def _cli() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except json.JSONDecodeError as ex:
        print(json.dumps({"error": f"invalid JSON payload: {ex}"}), file=sys.stderr)
        return 2

    mode = payload.get("mode", "validate")
    try:
        if mode == "validate":
            result = validate_source(payload.get("sourceText", ""))
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if mode == "transpile":
            from tradepulse_runtime.indicator_transpile import transpile

            result = transpile(payload.get("sourceText", ""), payload.get("dialect", "AUTO"))
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if mode == "compute":
            points = compute_series(
                payload["sourceText"],
                payload["bars"],
                payload.get("params") or {},
                payload.get("limit"),
                set(payload["seriesKeys"]),
                timeout=float(payload.get("timeout", DEFAULT_TIMEOUT)),
            )
            print(json.dumps({"points": points}, ensure_ascii=False))
            return 0
        raise IndicatorError(f"unknown mode: {mode}")
    except IndicatorError as ex:
        print(json.dumps({"message": str(ex)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except KeyError as ex:
        print(json.dumps({"message": f"missing field {ex}"}), file=sys.stderr)
        return 2
    except RecursionError:
        print(json.dumps({"message": "source too deeply nested"}), file=sys.stderr)
        return 1
    except Exception as ex:  # noqa: BLE001 — CLI 兜底：内部缺陷以固定文案退出，不吐 traceback
        print(
            json.dumps({"message": f"runtime internal error: {ex.__class__.__name__}"}),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
