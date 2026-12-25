"""Validate and execute user-defined custom indicators.

Contract (see docs/superpowers/specs/2026-10-10-custom-indicators-design.md):

    META = {
        "overlay": False,           # optional, default False
        "warmup": 250,              # optional, default 250, max 5000
        "params": [{"key": "n", "type": "int", "default": 9, "min": 2, "max": 100}],
        "series": [{"key": "k", "type": "line", "color": "#f0b90b"}],
    }

    def compute(ctx): ...          # ctx = {"params": {...}, "bars": [...]}

Sandbox: whitelisted builtins + math module, no imports.

Two execution boundaries, both bounded:

- ``compute_series`` / ``validate_source`` run user code **in this process**
  (single-worker daemon thread, wall-clock timeout). A Python thread cannot be
  killed, so they are only for the CLI worker and for tests.
- ``compute_series_isolated`` / ``validate_source_isolated`` spawn one fresh
  worker process per request with the worker environment allowlist, POSIX
  address-space rlimit, output caps and a hard kill on timeout. The FastAPI
  routes use these: a chart study's v1 snapshot/increment reaches them over
  HTTP, and the process must be terminable (review E2).
"""

from __future__ import annotations

import ast
import builtins as _builtins_module
import json
import math
import os
import random
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT = float(os.environ.get("INDICATOR_EXEC_TIMEOUT", "5"))
DEFAULT_WARMUP = 250
MAX_WARMUP = 5000
MAX_PARAMS = 8
MAX_SERIES = 6
MAX_SOURCE_BYTES = 256 * 1024
MAX_DRY_RUN_BARS = 300
# Isolated worker: request/response cap, parent-side wall clock margin over the
# child's own timeout (so the child's precise message wins), and concurrency.
MAX_IO_BYTES = 32 * 1024 * 1024
ISOLATED_TIMEOUT_MARGIN = 5.0
MAX_CONCURRENT_WORKERS = max(1, int(os.environ.get("INDICATOR_MAX_WORKERS", "4")))
_PACKAGE_PARENT = Path(__file__).resolve().parent.parent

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


class IndicatorRuntimeUnavailable(IndicatorError):
    """基础设施故障（worker 起不来 / 输出非法 / 并发耗尽）：不是用户代码错误。

    HTTP 层映射为非 4xx，让 Java 端的子进程兜底通道接手；用户代码的
    语法/运行/超时错误仍然是普通 ``IndicatorError``。
    """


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
    """Run ``fn`` in a daemon thread and give up after ``timeout`` seconds.

    A Python thread cannot be killed, so the runaway thread keeps spinning
    after this call. It is daemon-only on purpose: ``concurrent.futures``
    worker threads are joined by the executor's atexit hook, which made the
    CLI worker hang forever after a timeout (the parent then had to kill it at
    its own, later deadline — a slow chart request). Process isolation in
    ``_run_isolated`` is the real termination path.
    """
    outcome: dict[str, Any] = {}

    def _target() -> None:
        try:
            outcome["value"] = fn(*args)
        except BaseException as exc:  # noqa: BLE001 — re-raised on the caller's thread
            outcome["error"] = exc

    worker = threading.Thread(target=_target, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise IndicatorError(f"indicator execution exceeded timeout of {timeout}s")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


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
# Process-isolated execution (what the FastAPI routes use)
#
# 图表 v1 快照/增量走 HTTP 到本服务；如果在这里用线程执行用户代码，超时后线程
# 无法终止，计算与 HTTP 服务同 PID、同环境（评审 E2 实测 3/3 合成标志可见）。
# 因此每条请求都在新 worker 进程里跑：环境白名单、地址空间上限、I/O 上限、
# 超时硬杀并回收。worker 进程不继承父进程的数据库口令与 TRADEPULSE_* 配置。


_worker_slots = threading.BoundedSemaphore(MAX_CONCURRENT_WORKERS)


def _worker_command() -> list[str]:
    return [sys.executable, "-X", "utf8", "-m", "tradepulse_runtime.indicator_compute"]


def _worker_environment() -> dict[str, str]:
    """与 v2 图表 worker 同一份白名单（chart_compute.worker_environment）。"""
    from tradepulse_runtime.chart_compute import worker_environment

    return worker_environment()


def _run_isolated(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    """在一个新的 worker 进程里执行一次请求，返回其 JSON 输出。"""
    try:
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as ex:
        raise IndicatorError(f"indicator request is not JSON-serialisable: {type(ex).__name__}") from ex
    if len(body) > MAX_IO_BYTES:
        raise IndicatorError("indicator request exceeds the 32MB stdin cap")
    if not _worker_slots.acquire(timeout=max(1.0, min(timeout, 30.0))):
        raise IndicatorRuntimeUnavailable("indicator runtime is at capacity")
    try:
        try:
            proc = subprocess.Popen(  # noqa: S603 — fixed argv, no shell
                _worker_command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_worker_environment(),
                cwd=str(_PACKAGE_PARENT),
            )
        except OSError as ex:
            raise IndicatorRuntimeUnavailable(
                f"indicator worker failed to start: {type(ex).__name__}"
            ) from ex
        try:
            stdout, stderr = proc.communicate(body, timeout=timeout)
        except subprocess.TimeoutExpired:
            # 用户代码超时：worker 必须真的退出（不留孤儿进程）
            proc.kill()
            proc.wait()
            raise IndicatorError(
                f"indicator execution exceeded timeout of {timeout:.0f}s"
            ) from None
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            if proc.poll() is None:  # 防御性回收：worker 不派生子进程
                proc.kill()
                proc.wait()
    finally:
        _worker_slots.release()

    if len(stdout) > MAX_IO_BYTES:
        raise IndicatorRuntimeUnavailable("indicator worker output exceeds the 32MB cap")
    if proc.returncode == 0:
        try:
            return json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as ex:
            raise IndicatorRuntimeUnavailable(
                f"indicator worker returned invalid JSON: {type(ex).__name__}"
            ) from ex
    message = None
    try:
        message = json.loads(stderr.decode("utf-8")).get("message")
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        message = None
    if proc.returncode == 1 and isinstance(message, str):
        # worker 里的 IndicatorError：语法/运行/超时/输出校验，都是用户侧问题
        raise IndicatorError(message)
    raise IndicatorRuntimeUnavailable(
        f"indicator worker failed: WorkerExit({proc.returncode})"
    )


def compute_series_isolated(
    source: str,
    bars: list[dict[str, str]],
    params: dict[str, Any],
    limit: int | None,
    series_keys: set[str],
    timeout: float = DEFAULT_TIMEOUT,
) -> list[dict[str, Any]]:
    """在可终止的 worker 进程里执行 compute(ctx)，语义同 ``compute_series``。"""
    if not bars:
        return []
    payload: dict[str, Any] = {
        "mode": "compute",
        "sourceText": source,
        "bars": bars,
        "params": params,
        "seriesKeys": sorted(series_keys),
        "timeout": timeout,
    }
    if limit is not None:
        payload["limit"] = limit
    result = _run_isolated(payload, timeout + ISOLATED_TIMEOUT_MARGIN)
    points = result.get("points")
    if not isinstance(points, list):
        raise IndicatorRuntimeUnavailable("indicator worker returned no points")
    return points


def validate_source_isolated(source: str) -> dict[str, Any]:
    """在 worker 进程里做结构校验 + 合成试跑；永不抛出用户错误。"""
    try:
        result = _run_isolated(
            {"mode": "validate", "sourceText": source},
            DEFAULT_TIMEOUT + ISOLATED_TIMEOUT_MARGIN,
        )
    except IndicatorError as ex:
        # 基础设施故障也以 FAILED 返回：保存指标时给出确定结论，绝不在本进程试跑
        return {"status": "FAILED", "error": str(ex), "meta": None}
    if not isinstance(result, dict) or "status" not in result:
        return {
            "status": "FAILED",
            "error": "indicator worker returned an unexpected result",
            "meta": None,
        }
    return result


# ---------------------------------------------------------------------------
# CLI fallback (mirrors tradepulse_runtime.transpile __main__)


def _cli() -> int:
    from tradepulse_runtime.chart_compute import apply_worker_rlimits

    apply_worker_rlimits()
    try:
        raw = sys.stdin.buffer.read(MAX_IO_BYTES + 1)
    except OSError as ex:
        print(json.dumps({"message": f"invalid JSON payload: {ex}"}), file=sys.stderr)
        return 2
    if len(raw) > MAX_IO_BYTES:
        print(json.dumps({"message": "stdin exceeds the 32MB cap"}), file=sys.stderr)
        return 2
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as ex:
        print(json.dumps({"message": f"invalid JSON payload: {ex}"}), file=sys.stderr)
        return 2
    if not isinstance(payload, dict):
        print(json.dumps({"message": "payload must be a JSON object"}), file=sys.stderr)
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
        if mode == "strategy_signals":
            from tradepulse_runtime.strategy_signals import compute_strategy_signals

            result = compute_strategy_signals(
                payload["sourceText"],
                payload["bars"],
                payload.get("params") or {},
                warmup=int(payload.get("warmup", 0)),
                timeout=float(payload.get("timeout", DEFAULT_TIMEOUT)),
            )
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
