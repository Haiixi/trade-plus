"""Validate and execute user-defined chart studies (schemaVersion 2).

Contract (see docs/superpowers/specs/2026-11-27-indicator-strategy-chart-design.md
and docs/superpowers/api/2026-11-27-indicator-strategy-chart-api.md, section
"新 Python 图表脚本的运行时入口"):

    META = {
        "schemaVersion": 2,
        "kind": "indicator" | "strategy",
        "name": str,
        "overlay": bool,
        "warmup": int,              # bars of context the host passes per step
        "params": [{"key", "type": "int"|"float", "default", "min", "max"}],
        "series": [{"id", "kind": "line"|"histogram", "visible", "color", "width"}],
        "fills": [{"id", "a", "b", "color", "opacity"}],
        "events": [{"kind", "title", "marker": {...}}],
        "capabilities": [...],
    }

    def init(params) -> state
    def step(ctx, state) -> {"state": state, "ops": [point/event ops]}

Each call of ``step`` handles exactly one confirmed bar.
``ctx = {"params", "bar", "bars" (trailing window, oldest first, ends with the
current bar), "index" (0-based session index), "phase": "confirmed"}``.

Sandbox: whitelisted builtins + math module, no imports, no dunder access, no
classes/generators/async; wall-clock timeout via a daemon worker thread (the
runaway thread is abandoned — a Python thread cannot be killed — but being
daemon-only it can never block interpreter exit; ``run_isolated`` is the real
termination path because it kills the whole worker process, and container
limits remain the backstop).

Isolation: ``run_isolated`` spawns a fresh ``python -m
tradepulse_runtime.chart_compute`` worker per request with an allowlist
environment (``worker_environment``) so the worker never sees database or
trading configuration (``PG_DSN``, ``TRADEPULSE_*`` are dropped). On POSIX the
worker caps its own address space with ``RLIMIT_AS`` at start-up; Windows has
no ``resource`` module, so the cap is skipped silently there and the
container/job-object limits are the backstop.

This module never touches the trading stack: no strategy_runner, no
execution_engine, no database, no sockets. Chart studies only produce visual
signals.
"""

from __future__ import annotations

import ast
import builtins as _builtins_module
import copy
import json
import math
import os
import random
import re
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from tradepulse_runtime.analysis import core_prelude

DEFAULT_TIMEOUT = float(os.environ.get("CHART_EXEC_TIMEOUT", "10"))
_CORE_PRELUDE = core_prelude()
MAX_WARMUP = 5000
MAX_PARAMS = 96
MAX_SERIES = 8
MAX_FILLS = 4
MAX_EVENTS = 16
MAX_NAME_CHARS = 64
MAX_EVENT_TEXT_CHARS = 8
MAX_SOURCE_BYTES = 256 * 1024
MAX_STATE_BYTES = 256 * 1024
MAX_BARS = 5000
MAX_OPS_PER_BAR = 64
# 对象登记表上限：一次会话最多累积这么多对象（超出即拒绝，避免内存无界）
MAX_REGISTRY_OBJECTS = 2000
MAX_DRY_RUN_BARS = 400
# Cap for the CLI worker's stdin and for the parent-side stdout of run_isolated.
MAX_IO_BYTES = 32 * 1024 * 1024
# POSIX-only worker address-space cap; skipped silently on Windows (no
# `resource` module) where container limits are the backstop.
WORKER_MAX_AS_BYTES = 512 * 1024 * 1024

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

_ALLOWED_PARAM_TYPES = frozenset({"int", "float", "bool", "enum", "color", "timeframe"})
_ALLOWED_SERIES_KINDS = frozenset({"line", "histogram"})
_ALLOWED_CAPABILITIES = frozenset({"line", "histogram", "segments", "fillBetween", "marker", "objects", "barColor"})
_ALLOWED_MARKER_POSITIONS = frozenset({"aboveBar", "belowBar"})
_ALLOWED_MARKER_SHAPES = frozenset({"labelUp", "labelDown"})
_ALLOWED_MARKER_SIZES = frozenset({"tiny", "small", "medium", "large"})
_ALLOWED_KINDS = frozenset({"indicator", "strategy"})

_BAR_FIELDS = ("openTime", "closeTime", "open", "high", "low", "close", "volume")
_PRICE_FIELDS = ("open", "high", "low", "close", "volume")

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_EVENT_KIND_RE = re.compile(r"^[a-z][A-Za-z0-9]{0,31}$")
_ENUM_OPTION_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-/ ]{0,31}$")
# timeframe：空串（跟随图表）或 1m / 5m / 15m / 1h / 4H / 1D / 1W / 1M 这类周期表达式
_TIMEFRAME_RE = re.compile(r"^(?:\d{1,4}[mhHdDwW]|[1-9]\d{0,3}|[DWM])$")
_TOP_LEVEL_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?Z$")
# SMC / analysis objects (AC-08/AC-09): stable ids so the same object re-emitted on a
# later bar updates in place, and a "deleted" object can never be resurrected.
_OBJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_\-.]{0,63}$")
_OBJECT_TYPE_RE = re.compile(r"^[a-z][A-Za-z0-9]{0,31}$")
_OBJECT_STATUSES = frozenset({"active", "confirmed", "mitigated", "invalidated", "deleted"})
_ISO_TS_RE = _TIME_RE

_PACKAGE_PARENT = Path(__file__).resolve().parent.parent

# Environment variables the worker is allowed to inherit; everything else
# (notably PG_DSN and TRADEPULSE_*) is dropped.
_WORKER_ENV_ALLOWLIST = (
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC", "PATHEXT",
    "HOME", "LANG", "LC_ALL",
)


class ChartError(Exception):
    """Validation or execution failure with a user-facing message."""


# ---------------------------------------------------------------------------
# META extraction / structural validation


def _literal_meta(tree: ast.Module) -> dict[str, Any]:
    metas: list[dict[str, Any]] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == "META":
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, SyntaxError) as ex:
                    raise ChartError("META must be a literal dict (no expressions)") from ex
                if not isinstance(value, dict):
                    raise ChartError("META must be a dict literal")
                metas.append(value)
    if len(metas) != 1:
        raise ChartError("chart study must assign exactly one literal META dict")
    return metas[0]


def _validate_param_spec(spec: Any, index: int) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ChartError(f"META params[{index}] must be an object")
    key = spec.get("key")
    if not isinstance(key, str) or not _NAME_RE.match(key):
        raise ChartError(f"META params[{index}].key must be a simple identifier")
    ptype = spec.get("type", "float")
    if ptype not in _ALLOWED_PARAM_TYPES:
        raise ChartError(
            f"META params[{index}].type must be one of {sorted(_ALLOWED_PARAM_TYPES)}"
        )
    out: dict[str, Any] = {"key": key, "type": ptype}
    if ptype == "bool":
        default_bool = spec.get("default", False)
        if not isinstance(default_bool, bool):
            raise ChartError(f"META params[{index}].default must be a boolean")
        out["default"] = default_bool
        # 可选的双语文案：{"zh": "...", "en": "..."}
        labels = spec.get("labels")
        if labels is not None:
            _validate_param_labels(labels, index)
            out["labels"] = {"zh": labels.get("zh", key), "en": labels.get("en", key)}
        _validate_param_form_metadata(spec, out, index)
        return out
    if ptype == "enum":
        options = spec.get("options")
        if not isinstance(options, list) or not options:
            raise ChartError(f"META params[{index}].options must be a non-empty list")
        cleaned: list[str] = []
        for option in options:
            if not isinstance(option, str) or not _ENUM_OPTION_RE.match(option):
                raise ChartError(
                    f"META params[{index}].options must be short identifiers"
                )
            if option in cleaned:
                raise ChartError(f"META params[{index}].options must be unique")
            cleaned.append(option)
        default_enum = spec.get("default", cleaned[0])
        if default_enum not in cleaned:
            raise ChartError(
                f"META params[{index}].default must be one of {cleaned}"
            )
        out["options"] = cleaned
        out["default"] = default_enum
        option_labels = spec.get("optionLabels")
        if option_labels is not None:
            if not isinstance(option_labels, dict):
                raise ChartError(f"META params[{index}].optionLabels must be an object")
            out["optionLabels"] = {
                option: {
                    "zh": str((option_labels.get(option) or {}).get("zh", option)),
                    "en": str((option_labels.get(option) or {}).get("en", option)),
                }
                for option in cleaned
            }
        labels = spec.get("labels")
        if labels is not None:
            _validate_param_labels(labels, index)
            out["labels"] = {"zh": labels.get("zh", key), "en": labels.get("en", key)}
        _validate_param_form_metadata(spec, out, index)
        return out
    if ptype == "color":
        default_color = spec.get("default", "#7a6ff0")
        if not isinstance(default_color, str) or not _COLOR_RE.match(default_color):
            raise ChartError(f"META params[{index}].default must match #RRGGBB")
        out["default"] = default_color.upper()
        labels = spec.get("labels")
        if labels is not None:
            _validate_param_labels(labels, index)
            out["labels"] = {"zh": labels.get("zh", key), "en": labels.get("en", key)}
        _validate_param_form_metadata(spec, out, index)
        return out
    if ptype == "timeframe":
        default_tf = spec.get("default", "")
        if not isinstance(default_tf, str) or (default_tf and not _TIMEFRAME_RE.match(default_tf)):
            raise ChartError(f"META params[{index}].default must be a timeframe like 15m or 1D")
        out["default"] = default_tf
        labels = spec.get("labels")
        if labels is not None:
            _validate_param_labels(labels, index)
            out["labels"] = {"zh": labels.get("zh", key), "en": labels.get("en", key)}
        _validate_param_form_metadata(spec, out, index)
        return out
    default = spec.get("default", 0)
    if isinstance(default, bool) or not isinstance(default, (int, float)):
        raise ChartError(f"META params[{index}].default must be a number")
    out["default"] = default
    for opt in ("min", "max", "step"):
        if opt in spec:
            v = spec[opt]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ChartError(f"META params[{index}].{opt} must be a number")
            out[opt] = v
    if "min" in out and out["default"] < out["min"]:
        raise ChartError(
            f"META params[{index}].default {out['default']} out of bounds "
            f"[{out.get('min')}, {out.get('max')}]"
        )
    if "max" in out and out["default"] > out["max"]:
        raise ChartError(
            f"META params[{index}].default {out['default']} out of bounds "
            f"[{out.get('min')}, {out.get('max')}]"
        )
    labels = spec.get("labels")
    if labels is not None:
        _validate_param_labels(labels, index)
        out["labels"] = {"zh": labels.get("zh", key), "en": labels.get("en", key)}
    _validate_param_form_metadata(spec, out, index)
    return out


def _validate_param_labels(labels: Any, index: int) -> None:
    """参数名双语文案：{"zh": str, "en": str}（两者都可缺省，缺省回退到 key）。"""
    if not isinstance(labels, dict):
        raise ChartError(f"META params[{index}].labels must be an object")
    for lang in ("zh", "en"):
        value = labels.get(lang)
        if value is not None and (not isinstance(value, str) or len(value) > MAX_NAME_CHARS):
            raise ChartError(f"META params[{index}].labels.{lang} must be a short string")


def _validate_param_form_metadata(spec: dict[str, Any], out: dict[str, Any], index: int) -> None:
    """TV 风格表单元数据（所有参数类型通用，全部可选、向后兼容）：

    - ``group``：分组 id（非空短字符串），前端按它把参数聚成 TV 的分组面板；
    - ``groupLabels``：分组的双语标题 ``{"zh", "en"}``（缺省语言回退到 group id）；
    - ``inline``：同一行内联组合的控件标识（如 TV 的 ``ibull``）；
    - ``tooltip``：悬停说明的双语文案 ``{"zh", "en"}``；
    - ``hidden``：True 表示向后兼容的旧参数，不在默认表单平铺显示，但校验/脚本照常接受。
    """
    group = spec.get("group")
    if group is not None:
        if not isinstance(group, str) or not group or len(group) > MAX_NAME_CHARS:
            raise ChartError(f"META params[{index}].group must be a non-empty short string")
        out["group"] = group
    group_labels = spec.get("groupLabels")
    if group_labels is not None:
        if not isinstance(group_labels, dict):
            raise ChartError(f"META params[{index}].groupLabels must be an object")
        for lang in ("zh", "en"):
            value = group_labels.get(lang)
            if value is not None and (
                not isinstance(value, str) or not value or len(value) > MAX_NAME_CHARS
            ):
                raise ChartError(
                    f"META params[{index}].groupLabels.{lang} must be a short string"
                )
        out["groupLabels"] = {
            "zh": group_labels.get("zh", out.get("group", "")),
            "en": group_labels.get("en", out.get("group", "")),
        }
    inline = spec.get("inline")
    if inline is not None:
        if not isinstance(inline, str) or not inline or len(inline) > MAX_NAME_CHARS:
            raise ChartError(f"META params[{index}].inline must be a non-empty short string")
        out["inline"] = inline
    tooltip = spec.get("tooltip")
    if tooltip is not None:
        if not isinstance(tooltip, dict):
            raise ChartError(f"META params[{index}].tooltip must be an object")
        for lang in ("zh", "en"):
            value = tooltip.get(lang)
            if value is not None and (
                not isinstance(value, str) or len(value) > MAX_NAME_CHARS
            ):
                raise ChartError(f"META params[{index}].tooltip.{lang} must be a short string")
        tooltip_zh = tooltip.get("zh")
        tooltip_en = tooltip.get("en")
        out["tooltip"] = {
            "zh": tooltip_zh if tooltip_zh is not None else (tooltip_en or ""),
            "en": tooltip_en if tooltip_en is not None else (tooltip_zh or ""),
        }
    hidden = spec.get("hidden")
    if hidden is not None:
        if not isinstance(hidden, bool):
            raise ChartError(f"META params[{index}].hidden must be a boolean")
        out["hidden"] = hidden

def _validate_series_spec(spec: Any, index: int) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ChartError(f"META series[{index}] must be an object")
    sid = spec.get("id")
    if not isinstance(sid, str) or not _NAME_RE.match(sid):
        raise ChartError(f"META series[{index}].id must be a simple identifier")
    kind = spec.get("kind", "line")
    if kind not in _ALLOWED_SERIES_KINDS:
        raise ChartError(f"META series[{index}].kind must be line or histogram")
    out: dict[str, Any] = {"id": sid, "kind": kind, "gapPolicy": "segments"}
    title = spec.get("title")
    if title is not None:
        if not isinstance(title, str) or len(title) > MAX_NAME_CHARS:
            raise ChartError(f"META series[{index}].title must be a short string")
        out["title"] = title
    visible = spec.get("visible", True)
    if not isinstance(visible, bool):
        raise ChartError(f"META series[{index}].visible must be a boolean")
    out["visible"] = visible
    color = spec.get("color")
    if color is not None:
        if not isinstance(color, str) or not _COLOR_RE.match(color):
            raise ChartError(f"META series[{index}].color must match #RRGGBB")
        out["color"] = color
    width = spec.get("width", 1)
    if isinstance(width, bool) or not isinstance(width, int) or not 1 <= width <= 5:
        raise ChartError(f"META series[{index}].width must be an int in 1..5")
    out["width"] = width
    return out


def _validate_fill_spec(spec: Any, index: int, series_ids: set[str]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ChartError(f"META fills[{index}] must be an object")
    out: dict[str, Any] = {"gapPolicy": "intersection"}
    for side in ("a", "b"):
        ref = spec.get(side)
        if not isinstance(ref, str) or ref not in series_ids:
            raise ChartError(
                f"META fills[{index}].{side} must reference a declared series id "
                f"(got {ref!r}, declared: {sorted(series_ids)})"
            )
        out[side] = ref
    fill_id = spec.get("id")
    if fill_id is not None:
        if not isinstance(fill_id, str) or not _NAME_RE.match(fill_id):
            raise ChartError(f"META fills[{index}].id must be a simple identifier")
        out["id"] = fill_id
    color = spec.get("color")
    if color is not None:
        if not isinstance(color, str) or not _COLOR_RE.match(color):
            raise ChartError(f"META fills[{index}].color must match #RRGGBB")
        out["color"] = color
    opacity = spec.get("opacity")
    if opacity is not None:
        if isinstance(opacity, bool) or not isinstance(opacity, (int, float)):
            raise ChartError(f"META fills[{index}].opacity must be a number")
        if not 0.0 <= opacity <= 1.0:
            raise ChartError(f"META fills[{index}].opacity must be within 0..1")
        out["opacity"] = opacity
    return out


def _validate_marker(marker: Any, where: str) -> dict[str, Any] | None:
    if marker is None:
        return None
    if not isinstance(marker, dict):
        raise ChartError(f"{where} must be an object")
    out: dict[str, Any] = {}
    position = marker.get("position")
    if position not in _ALLOWED_MARKER_POSITIONS:
        raise ChartError(f"{where}.position must be aboveBar or belowBar")
    out["position"] = position
    shape = marker.get("shape")
    if shape not in _ALLOWED_MARKER_SHAPES:
        raise ChartError(f"{where}.shape must be labelUp or labelDown")
    out["shape"] = shape
    text = marker.get("text", "")
    if not isinstance(text, str) or len(text) > MAX_EVENT_TEXT_CHARS:
        raise ChartError(f"{where}.text must be a string of at most {MAX_EVENT_TEXT_CHARS} chars")
    out["text"] = text
    for key in ("color", "textColor"):
        value = marker.get(key)
        if value is not None:
            if not isinstance(value, str) or not _COLOR_RE.match(value):
                raise ChartError(f"{where}.{key} must match #RRGGBB")
            out[key] = value
    size = marker.get("size")
    if size is not None:
        if size not in _ALLOWED_MARKER_SIZES:
            raise ChartError(f"{where}.size must be tiny, small, medium or large")
        out["size"] = size
    return out


def _validate_event_spec(spec: Any, index: int) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ChartError(f"META events[{index}] must be an object")
    kind = spec.get("kind")
    if not isinstance(kind, str) or not _EVENT_KIND_RE.match(kind):
        raise ChartError(
            f"META events[{index}].kind must match ^[a-z][A-Za-z0-9]{{0,31}}$"
        )
    out: dict[str, Any] = {"kind": kind}
    title = spec.get("title")
    if title is not None:
        if not isinstance(title, str) or len(title) > MAX_NAME_CHARS:
            raise ChartError(f"META events[{index}].title must be a short string")
        out["title"] = title
    out["marker"] = _validate_marker(spec.get("marker"), f"META events[{index}].marker")
    return out


def _validate_meta(meta: dict[str, Any]) -> dict[str, Any]:
    schema_version = meta.get("schemaVersion")
    if schema_version != 2 or isinstance(schema_version, bool):
        raise ChartError("META.schemaVersion must be 2")

    kind = meta.get("kind")
    if kind not in _ALLOWED_KINDS:
        raise ChartError("META.kind must be indicator or strategy")

    name = meta.get("name")
    if not isinstance(name, str) or not name or len(name) > MAX_NAME_CHARS:
        raise ChartError(f"META.name must be a string of at most {MAX_NAME_CHARS} chars")

    overlay = meta.get("overlay", False)
    if not isinstance(overlay, bool):
        raise ChartError("META.overlay must be a boolean")

    warmup = meta.get("warmup", 0)
    if isinstance(warmup, bool) or not isinstance(warmup, int) or not 0 <= warmup <= MAX_WARMUP:
        raise ChartError(f"META.warmup must be an int in 0..{MAX_WARMUP}")

    raw_params = meta.get("params", [])
    if not isinstance(raw_params, list) or len(raw_params) > MAX_PARAMS:
        raise ChartError(f"META params must be a list of at most {MAX_PARAMS}")
    params = [_validate_param_spec(s, i) for i, s in enumerate(raw_params)]
    param_keys = [p["key"] for p in params]
    if len(set(param_keys)) != len(param_keys):
        raise ChartError("META params keys must be unique")

    raw_series = meta.get("series", [])
    if not isinstance(raw_series, list) or len(raw_series) > MAX_SERIES:
        raise ChartError(f"META series must be a list of at most {MAX_SERIES}")
    series = [_validate_series_spec(s, i) for i, s in enumerate(raw_series)]
    series_ids = [s["id"] for s in series]
    if len(set(series_ids)) != len(series_ids):
        raise ChartError("META series ids must be unique")

    raw_fills = meta.get("fills", [])
    if not isinstance(raw_fills, list) or len(raw_fills) > MAX_FILLS:
        raise ChartError(f"META fills must be a list of at most {MAX_FILLS}")
    fills = [_validate_fill_spec(s, i, set(series_ids)) for i, s in enumerate(raw_fills)]

    raw_events = meta.get("events", [])
    if not isinstance(raw_events, list) or len(raw_events) > MAX_EVENTS:
        raise ChartError(f"META events must be a list of at most {MAX_EVENTS}")
    events = [_validate_event_spec(s, i) for i, s in enumerate(raw_events)]
    event_kinds = [e["kind"] for e in events]
    if len(set(event_kinds)) != len(event_kinds):
        raise ChartError("META events kinds must be unique")

    capabilities = meta.get("capabilities", [])
    if not isinstance(capabilities, list) or any(c not in _ALLOWED_CAPABILITIES for c in capabilities):
        raise ChartError(
            "META.capabilities must be a subset of "
            f"{sorted(_ALLOWED_CAPABILITIES)}"
        )

    # Required capabilities are the declared set plus whatever the declared
    # layers need (lines are drawn segmented; fills need fillBetween; events
    # need marker support).
    derived = set(capabilities)
    if series:
        derived.add("segments")
    if any(s["kind"] == "line" for s in series):
        derived.add("line")
    if any(s["kind"] == "histogram" for s in series):
        derived.add("histogram")
    if fills:
        derived.add("fillBetween")
    if events:
        derived.add("marker")

    return {
        "schemaVersion": 2,
        "kind": kind,
        "name": name,
        "overlay": overlay,
        "warmup": warmup,
        "params": params,
        "series": series,
        "fills": fills,
        "events": events,
        "requiredCapabilities": sorted(derived),
    }


# ---------------------------------------------------------------------------
# Static AST guards


def _reject_imports(tree: ast.Module) -> None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise ChartError("imports are not allowed in chart studies")


def _reject_dunder_access(tree: ast.Module) -> None:
    """Block object-graph escape chains (__class__/__base__/__globals__ etc)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            raise ChartError(f"dunder attribute access not allowed: {node.attr}")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ChartError(f"dunder name not allowed: {node.id}")


def _reject_forbidden_constructs(tree: ast.Module) -> None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            raise ChartError(f"{type(node).__name__.lower()} statements are not allowed")
        if isinstance(node, ast.ClassDef):
            raise ChartError("class definitions are not allowed in chart studies")
        if isinstance(node, (ast.AsyncFunctionDef, ast.Await, ast.Yield, ast.YieldFrom)):
            raise ChartError("async/generator constructs are not allowed in chart studies")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.decorator_list:
            raise ChartError("decorators are not allowed in chart studies")


def _check_toplevel_statements(tree: ast.Module) -> None:
    """Top level: a docstring, UPPER_CASE literal constants, META, init, step."""
    functions: dict[str, ast.FunctionDef] = {}
    meta_assigns = 0
    for position, node in enumerate(tree.body):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            if position != 0:
                raise ChartError("only a module docstring is allowed as an expression statement")
            continue
        if isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                raise ChartError("top-level assignments must target a single plain name")
            name = node.targets[0].id
            if not _TOP_LEVEL_NAME_RE.match(name):
                raise ChartError(
                    f"top-level constant {name!r} must be UPPER_CASE"
                )
            try:
                ast.literal_eval(node.value)
            except (ValueError, SyntaxError) as ex:
                raise ChartError(
                    f"top-level constant {name} must be a literal value"
                ) from ex
            if name == "META":
                meta_assigns += 1
            continue
        if isinstance(node, ast.FunctionDef):
            if node.name not in ("init", "step"):
                raise ChartError(
                    f"top-level function {node.name!r} not allowed (only init and step)"
                )
            if node.name in functions:
                raise ChartError(f"chart study must define {node.name} exactly once")
            _check_function_signature(node, node.name)
            functions[node.name] = node
            continue
        raise ChartError(
            f"top-level statement {position + 1} ({type(node).__name__}) not allowed; "
            "only a docstring, UPPER_CASE literal constants, META, init and step"
        )
    if meta_assigns != 1:
        raise ChartError("chart study must assign exactly one literal META dict")
    if "init" not in functions:
        raise ChartError("chart study must define init(params)")
    if "step" not in functions:
        raise ChartError("chart study must define step(ctx, state)")


def _check_function_signature(node: ast.FunctionDef, name: str) -> None:
    args = node.args
    if name == "init":
        expected = 1
    else:
        expected = 2
    if (
        args.posonlyargs
        or args.kwonlyargs
        or args.vararg is not None
        or args.kwarg is not None
        or args.defaults
        or args.kw_defaults
        or len(args.args) != expected
        or node.returns is not None
        or any(arg.annotation is not None for arg in args.args)
    ):
        raise ChartError(
            f"{name} must take exactly {expected} positional parameters "
            f"without defaults or annotations"
        )


def _parse_and_guard(source: str) -> ast.Module:
    """Shared static guards for the validate and compute paths."""
    if not isinstance(source, str) or not source.strip():
        raise ChartError("sourceText must not be empty")
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ChartError("sourceText exceeds 256KB limit")
    try:
        tree = ast.parse(source)
    except SyntaxError as ex:
        raise ChartError(_format_error("syntax error", ex)) from ex
    except RecursionError as ex:
        raise ChartError("source too deeply nested") from ex
    _reject_imports(tree)
    _reject_dunder_access(tree)
    _reject_forbidden_constructs(tree)
    _check_toplevel_statements(tree)
    return tree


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
        "__name__": "chart_study",
        "__builtins__": allowed,
        "math": math,
        # 十进制精确算术：价格与阈值来自十进制串，float 的二进制残差会让
        # ``p > t`` 在数学上恰好相等时误判（评审 E3）。脚本用
        # ``Decimal(str(x))`` 还原原始十进制值后比较，不引入容差。
        "Decimal": Decimal,
    }


def _format_error(prefix: str, exc: BaseException) -> str:
    location = ""
    if isinstance(exc, SyntaxError) and exc.lineno is not None:
        location = f" (line {exc.lineno})"
    else:
        tb = getattr(exc, "__traceback__", None)
        user_line = None
        while tb is not None:
            # <chart_study> is the co_filename of the exec'd user code.
            if tb.tb_frame.f_code.co_filename == "<chart_study>":
                user_line = tb.tb_lineno
            tb = tb.tb_next
        if user_line is not None:
            location = f" (line {user_line})"
    message = str(exc).strip() or exc.__class__.__name__
    return f"{prefix}{location}: {message}"[:1000]


def _run_with_timeout(fn, *args, timeout: float = DEFAULT_TIMEOUT) -> Any:
    """Run ``fn`` in a daemon thread; abandon it on timeout.

    A Python thread cannot be killed, so the runaway thread keeps spinning
    after this call. The thread is daemon-only on purpose: it can never block
    interpreter exit (``concurrent.futures`` executor threads would — their
    atexit hook joins them, hanging the process). Process isolation is the
    real termination path: ``run_isolated`` kills the whole worker process,
    and container/job-object limits are the backstop.
    """
    outcome: dict[str, Any] = {}

    def _target():
        try:
            outcome["value"] = fn(*args)
        except BaseException as exc:  # noqa: BLE001 — propagated to the caller
            outcome["error"] = exc

    worker = threading.Thread(target=_target, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise ChartError(
            f"chart study execution exceeded timeout of {timeout}s"
        )
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


# ---------------------------------------------------------------------------
# Request / bar validation


def _parse_time(value: Any, field: str) -> None:
    if not isinstance(value, str) or not _TIME_RE.match(value):
        raise ChartError(
            f"{field} must be an ISO-8601 UTC string like 2026-11-27T00:00:00Z"
        )
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as ex:
        raise ChartError(f"{field} is not a valid timestamp: {value!r}") from ex


def _validate_bars(bars: Any) -> list[dict[str, str]]:
    if not isinstance(bars, list):
        raise ChartError("bars must be a list")
    if len(bars) > MAX_BARS:
        raise ChartError(f"bars exceeds the {MAX_BARS}-bar limit per request")
    prev_time: str | None = None
    for i, bar in enumerate(bars):
        if not isinstance(bar, dict):
            raise ChartError(f"bars[{i}] must be an object")
        extra = set(bar) - set(_BAR_FIELDS)
        if extra:
            raise ChartError(f"bars[{i}] has unknown fields: {sorted(extra)}")
        for field in _BAR_FIELDS:
            if field not in bar:
                raise ChartError(f"bars[{i}] is missing field {field!r}")
            value = bar[field]
            if not isinstance(value, str):
                raise ChartError(f"bars[{i}].{field} must be a string")
        for field in ("openTime", "closeTime"):
            _parse_time(bar[field], f"bars[{i}].{field}")
        for field in _PRICE_FIELDS:
            try:
                number = float(bar[field])
            except ValueError as ex:
                raise ChartError(
                    f"bars[{i}].{field} must convert to a number: {bar[field]!r}"
                ) from ex
            if not math.isfinite(number):
                raise ChartError(f"bars[{i}].{field} must be finite")
        if prev_time is not None and bar["openTime"] <= prev_time:
            raise ChartError(
                f"bars[{i}].openTime must be strictly ascending and unique"
            )
        prev_time = bar["openTime"]
    return bars


def _resolve_params(params: Any, meta: dict[str, Any]) -> dict[str, Any]:
    """按声明类型解析参数：int/float 做数值与边界校验，bool/enum/color 做取值校验。"""
    resolved: dict[str, Any] = {p["key"]: p["default"] for p in meta["params"]}
    if params is None:
        return resolved
    if not isinstance(params, dict):
        raise ChartError("params must be an object or null")
    specs = {p["key"]: p for p in meta["params"]}
    for key, value in params.items():
        spec = specs.get(key)
        if spec is None:
            raise ChartError(
                f"unknown param {key!r} (declared: {sorted(specs)})"
            )
        ptype = spec["type"]
        if ptype == "bool":
            if isinstance(value, bool):
                resolved[key] = value
            elif isinstance(value, int) and value in (0, 1):
                resolved[key] = bool(value)
            else:
                raise ChartError(f"param {key!r} must be a boolean")
            continue
        if ptype == "enum":
            if not isinstance(value, str) or value not in spec["options"]:
                raise ChartError(
                    f"param {key!r} must be one of {spec['options']}"
                )
            resolved[key] = value
            continue
        if ptype == "color":
            if not isinstance(value, str) or not _COLOR_RE.match(value):
                raise ChartError(f"param {key!r} must match #RRGGBB")
            resolved[key] = value.upper()
            continue
        if ptype == "timeframe":
            if not isinstance(value, str) or (value and not _TIMEFRAME_RE.match(value)):
                raise ChartError(f"param {key!r} must be a timeframe like 15m or 1D")
            resolved[key] = value
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ChartError(f"param {key!r} must be a number")
        if not math.isfinite(float(value)):
            raise ChartError(f"param {key!r} must be finite")
        if ptype == "int":
            if isinstance(value, float) and not value.is_integer():
                raise ChartError(f"param {key!r} must be an integer")
            number: int | float = int(value)
        else:
            number = float(value)
        if "min" in spec and number < spec["min"]:
            raise ChartError(f"param {key!r} below min {spec['min']}")
        if "max" in spec and number > spec["max"]:
            raise ChartError(f"param {key!r} above max {spec['max']}")
        resolved[key] = number
    return resolved


# ---------------------------------------------------------------------------
# Step-result validation / normalisation


def _validate_state(state: Any) -> str:
    try:
        encoded = json.dumps(state, allow_nan=False)
    except (TypeError, ValueError) as ex:
        raise ChartError(
            f"step state must be JSON-serialisable with finite numbers: {ex}"
        ) from ex
    if len(encoded.encode("utf-8")) > MAX_STATE_BYTES:
        raise ChartError("step state exceeds the 256KB limit")
    return encoded


def _normalize_value(value: Any, layer: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ChartError(f"point value for series {layer!r} must be a number or null")
    number = float(value)
    if not math.isfinite(number):
        raise ChartError(f"point value for series {layer!r} must be finite")
    return repr(number)


def _normalize_segment(segment: Any, layer: str) -> str | None:
    if segment is None:
        return None
    if isinstance(segment, bool):
        raise ChartError(f"point segment for series {layer!r} must be a string, int or null")
    if isinstance(segment, int):
        return str(segment)
    if isinstance(segment, str):
        return segment
    raise ChartError(f"point segment for series {layer!r} must be a string, int or null")


def _normalize_object(raw: Any, index: int) -> dict[str, Any]:
    """Validate one SMC/analysis object emitted by a chart study (AC-08/AC-09).

    Objects are *identified* payloads: the same ``id`` re-emitted on a later bar
    updates the object (lifecycle), ``status == "deleted"`` retracts it. This keeps
    revision semantics: a corrected history that no longer sees the object removes it.
    """
    where = f"ops[{index}].object"
    if not isinstance(raw, dict):
        raise ChartError(f"{where} must be an object")
    allowed = {
        "id", "type", "scope", "direction", "label", "style",
        "anchorTime", "confirmTime", "invalidateTime", "firstVisibleTime",
        "price", "status", "meta",
    }
    unknown = set(raw.keys()) - allowed
    if unknown:
        raise ChartError(f"{where} has unknown fields {sorted(unknown)}")
    object_id = raw.get("id")
    if not isinstance(object_id, str) or not _OBJECT_ID_RE.match(object_id):
        raise ChartError(f"{where}.id must match {_OBJECT_ID_RE.pattern}")
    obj_type = raw.get("type")
    if not isinstance(obj_type, str) or not _OBJECT_TYPE_RE.match(obj_type):
        raise ChartError(f"{where}.type must match {_OBJECT_TYPE_RE.pattern}")
    status = raw.get("status", "active")
    if status not in _OBJECT_STATUSES:
        raise ChartError(f"{where}.status must be one of {sorted(_OBJECT_STATUSES)}")

    out: dict[str, Any] = {"id": object_id, "type": obj_type, "status": status}
    scope = raw.get("scope")
    if scope is not None:
        if scope not in ("swing", "internal"):
            raise ChartError(f"{where}.scope must be 'swing' or 'internal'")
        out["scope"] = scope
    direction = raw.get("direction")
    if direction is not None:
        if direction not in ("bullish", "bearish"):
            raise ChartError(f"{where}.direction must be 'bullish' or 'bearish'")
        out["direction"] = direction
    label = raw.get("label")
    if label is not None:
        if not isinstance(label, str) or len(label) > 32:
            raise ChartError(f"{where}.label must be a string of at most 32 chars")
        out["label"] = label
    style = raw.get("style")
    if style is not None:
        if not isinstance(style, dict):
            raise ChartError(f"{where}.style must be an object")
        style_out: dict[str, Any] = {}
        color = style.get("color")
        if color is not None:
            if not isinstance(color, str) or not _COLOR_RE.match(color):
                raise ChartError(f"{where}.style.color must match #RRGGBB")
            style_out["color"] = color
        opacity = style.get("opacity")
        if opacity is not None:
            if not isinstance(opacity, (int, float)) or isinstance(opacity, bool):
                raise ChartError(f"{where}.style.opacity must be a number")
            if not 0.0 <= float(opacity) <= 1.0:
                raise ChartError(f"{where}.style.opacity must be within [0, 1]")
            style_out["opacity"] = round(float(opacity), 4)
        line_style = style.get("lineStyle")
        if line_style is not None:
            if line_style not in ("solid", "dashed", "dotted"):
                raise ChartError(f"{where}.style.lineStyle must be solid/dashed/dotted")
            style_out["lineStyle"] = line_style
        label_size = style.get("labelSize")
        if label_size is not None:
            if label_size not in ("tiny", "small", "normal"):
                raise ChartError(f"{where}.style.labelSize must be tiny/small/normal")
            style_out["labelSize"] = label_size
        if style_out:
            out["style"] = style_out
    for key in ("anchorTime", "confirmTime", "invalidateTime", "firstVisibleTime"):
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not _ISO_TS_RE.match(value):
            raise ChartError(f"{where}.{key} must be an ISO-8601 UTC timestamp")
        out[key] = value
    price = raw.get("price")
    if price is not None:
        out["price"] = _normalize_object_price(price, where)
    meta_value = raw.get("meta")
    if meta_value is not None:
        if not isinstance(meta_value, dict):
            raise ChartError(f"{where}.meta must be an object")
        out["meta"] = _normalize_object_meta(meta_value, where)
    return out


def _normalize_object_price(price: Any, where: str) -> dict[str, float]:
    """Price geometry: a band ``{top,bottom}`` or a level ``{value}``."""
    if not isinstance(price, dict):
        raise ChartError(f"{where}.price must be an object")
    keys = set(price.keys())
    if keys == {"value"}:
        value = _object_decimal(price["value"], f"{where}.price.value")
        return {"value": value}
    if keys != {"top", "bottom"}:
        raise ChartError(f"{where}.price must be {{top,bottom}} or {{value}}")
    top = _object_decimal(price["top"], f"{where}.price.top")
    bottom = _object_decimal(price["bottom"], f"{where}.price.bottom")
    if top < bottom:
        raise ChartError(f"{where}.price.top must be >= price.bottom")
    return {"top": top, "bottom": bottom}


def _object_decimal(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ChartError(f"{where} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ChartError(f"{where} must be a finite number")
    if abs(number) > 1e15:
        raise ChartError(f"{where} is out of range")
    return number


def _normalize_object_meta(meta: dict[str, Any], where: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if len(meta) > 16:
        raise ChartError(f"{where}.meta has too many keys (max 16)")
    for key, value in meta.items():
        if not isinstance(key, str) or not re.match(r"^[A-Za-z][A-Za-z0-9_]{0,23}$", key):
            raise ChartError(f"{where}.meta key {key!r} is not a simple identifier")
        if isinstance(value, bool) or isinstance(value, str):
            out[key] = value if isinstance(value, bool) else value[:64]
        elif isinstance(value, (int, float)):
            number = float(value)
            if not math.isfinite(number):
                raise ChartError(f"{where}.meta.{key} must be finite")
            out[key] = number
        else:
            raise ChartError(f"{where}.meta.{key} must be a string, number or boolean")
    return out


def _validate_step_result(
    raw: Any,
    series_ids: list[str],
    event_kinds: list[str],
    allow_bar_color: bool = False,
) -> tuple[Any, list[tuple[str, str | None, str | None]], list[str], list[dict[str, Any]], str | None]:
    """Validate one step result; return (state, points, event kinds, objects)."""
    if not isinstance(raw, dict) or set(raw.keys()) != {"state", "ops"}:
        raise ChartError(
            "step(ctx, state) must return exactly {\"state\", \"ops\"}"
        )
    state = raw["state"]
    ops = raw["ops"]
    if not isinstance(ops, list):
        raise ChartError("step ops must be a list")
    if len(ops) > MAX_OPS_PER_BAR:
        raise ChartError(f"step returned {len(ops)} ops (limit {MAX_OPS_PER_BAR} per bar)")

    points: list[tuple[str, str | None, str | None]] = []
    events: list[str] = []
    objects: list[dict[str, Any]] = []
    bar_color: str | None = None
    bar_color_set = False
    seen_layers: set[str] = set()
    for i, op in enumerate(ops):
        if not isinstance(op, dict):
            raise ChartError(f"ops[{i}] must be an object")
        op_type = op.get("op")
        if op_type == "point":
            if set(op.keys()) != {"op", "layer", "value", "segment"}:
                raise ChartError(
                    "point ops must have exactly the fields op/layer/value/segment"
                )
            layer = op["layer"]
            if layer not in series_ids:
                raise ChartError(
                    f"ops[{i}] targets unknown series {layer!r} (declared: {series_ids})"
                )
            if layer in seen_layers:
                raise ChartError(f"duplicate point op for series {layer!r} on one bar")
            seen_layers.add(layer)
            points.append(
                (layer, _normalize_value(op["value"], layer), _normalize_segment(op["segment"], layer))
            )
        elif op_type == "event":
            if set(op.keys()) != {"op", "kind"}:
                raise ChartError("event ops must have exactly the fields op/kind")
            kind = op["kind"]
            if kind not in event_kinds:
                raise ChartError(
                    f"ops[{i}] emits undeclared event kind {kind!r} (declared: {event_kinds})"
                )
            events.append(kind)
        elif op_type == "object":
            if set(op.keys()) != {"op", "object"}:
                raise ChartError("object ops must have exactly the fields op/object")
            objects.append(_normalize_object(op["object"], i))
        elif op_type == "barColor":
            # 逐 bar 着色（AC-09）：一根最多一次，null 表示恢复默认色
            if set(op.keys()) != {"op", "color"}:
                raise ChartError("barColor ops must have exactly the fields op/color")
            if not allow_bar_color:
                raise ChartError(
                    "barColor ops require META.capabilities to include 'barColor'"
                )
            if bar_color_set:
                raise ChartError("duplicate barColor op on one bar")
            color = op["color"]
            if color is not None:
                if not isinstance(color, str) or not _COLOR_RE.match(color):
                    raise ChartError("barColor color must match #RRGGBB or be null")
            bar_color = color
            bar_color_set = True
        else:
            raise ChartError(f"ops[{i}] has unknown op {op_type!r}")

    missing = [sid for sid in series_ids if sid not in seen_layers]
    if missing:
        raise ChartError(
            f"step must emit exactly one point op per declared series per bar "
            f"(missing: {missing})"
        )
    return state, points, events, objects, (bar_color if bar_color_set else None)


# ---------------------------------------------------------------------------
# Session runner


def _require_meta(source: str) -> dict[str, Any]:
    tree = _parse_and_guard(source)
    meta = _literal_meta(tree)
    return _validate_meta(meta)


@lru_cache(maxsize=64)
def _prepared_study(source: str) -> tuple[Any, dict[str, Any]]:
    """Compile and validate a chart study once per distinct source text.

    ``run_session`` is called per bar/revision in live use; static parsing,
    AST guards and META validation dominate that cost (several ms) against
    well under a millisecond of real per-bar work, so the static part is
    memoised per source.

    The cached ``meta`` dict is shared between calls and must be treated as
    READ-ONLY by every consumer: ``_execute_session`` and ``_resolve_params``
    only read from it, and per-request structures (params dict, ctx, series
    output) are built fresh each call. ``validate_source`` returns a
    ``copy.deepcopy`` of the meta so external callers can never mutate the
    cache. The compiled code object is immutable and safe to ``exec`` into a
    fresh namespace concurrently.
    """
    meta = _require_meta(source)
    code = compile(_CORE_PRELUDE + "\n" + source, "<chart_study>", "exec")
    return code, meta


def _execute_session(
    code: Any,
    params: dict[str, float],
    bars: list[dict[str, str]],
    meta: dict[str, Any],
    start_state: Any,
    consumed_count: int,
    step_from: int,
    phase: str = "confirmed",
    object_registry: Any = None,
    record_object_history: bool = False,
) -> dict[str, Any]:
    """Run init + step over the bars. Runs inside the timeout thread."""
    series_ids = [s["id"] for s in meta["series"]]
    event_kinds = [e["kind"] for e in meta["events"]]
    warmup = meta["warmup"]

    namespace = _restricted_namespace()
    try:
        exec(code, namespace)  # noqa: S102 — intentional sandbox eval of user chart study
    except ChartError:
        raise
    except BaseException as ex:  # noqa: BLE001 — user code can raise anything
        raise ChartError(_format_error("source failed to load", ex)) from ex
    init_fn = namespace.get("init")
    step_fn = namespace.get("step")
    if not callable(init_fn) or not callable(step_fn):
        raise ChartError("chart study must define callable init(params) and step(ctx, state)")

    state = start_state
    if consumed_count == 0:
        try:
            state = init_fn(dict(params))
            _validate_state(state)
        except ChartError:
            raise
        except BaseException as ex:  # noqa: BLE001
            raise ChartError(_format_error("init failed", ex)) from ex

    series_out: dict[str, list[dict[str, Any]]] = {sid: [] for sid in series_ids}
    events_out: list[dict[str, Any]] = []
    objects_out: dict[str, dict[str, Any]] = {}
    # 回放对象版本历史：按 bar 记录对象每次变化（含 deleted 墓碑）。正常实时会话不启用，
    # 只有 asOf 历史会话需要它，避免客户端用「会话终点状态」回放时泄露未来几何。
    object_history_out: list[dict[str, Any]] = []
    object_history_last: dict[str, dict[str, Any]] = {}
    object_history_deleted: set[str] = set()
    # 对象是按 id 累积的会话级登记表：增量调用必须把上一段的对象集合传回来，
    # 否则「逐根计算」会比「一次算完」少掉早期对象（AC-07/AC-08 的同终点一致性）。
    if object_registry is not None:
        if not isinstance(object_registry, list):
            raise ChartError("object_registry must be a list")
        if len(object_registry) > MAX_REGISTRY_OBJECTS:
            raise ChartError(f"object_registry exceeds {MAX_REGISTRY_OBJECTS} objects")
        for index, entry in enumerate(object_registry):
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                raise ChartError(f"object_registry[{index}] must be an object with a string id")
            objects_out[entry["id"]] = copy.deepcopy(entry)
    candle_colors: dict[str, str] = {}
    allow_bar_color = "barColor" in meta.get("requiredCapabilities", [])
    deleted_objects: set[str] = set()
    marker_by_kind = {e["kind"]: e["marker"] for e in meta["events"]}
    last_open_time: str | None = None

    for i in range(step_from, len(bars)):
        bar = bars[i]
        window = bars[max(0, i - warmup): i + 1]
        ctx = {
            "params": dict(params),
            "bar": bar,
            "bars": window,
            "index": consumed_count + (i - step_from),
            "phase": phase,
        }
        try:
            raw = step_fn(ctx, state)
            state, points, kinds, objects, bar_color = _validate_step_result(
                raw, series_ids, event_kinds, allow_bar_color
            )
            # Every step's state must be a JSON checkpoint (finite numbers,
            # within the size cap) so the host can persist and resume it.
            _validate_state(state)
        except ChartError:
            raise
        except BaseException as ex:  # noqa: BLE001
            raise ChartError(_format_error("step failed", ex)) from ex

        open_time = bar["openTime"]
        close_time = bar["closeTime"]
        if bar_color is not None:
            candle_colors[open_time] = bar_color
        for layer, value, segment in points:
            series_out[layer].append({"t": open_time, "v": value, "segmentId": segment})
        # Object lifecycle: same id updates in place, "deleted" retracts it. A retracted
        # id stays retracted for the rest of the session (revision-correct: a corrected
        # history that no longer sees the object must not resurrect it).
        for obj in objects:
            object_id = obj["id"]
            if obj["status"] == "deleted":
                objects_out.pop(object_id, None)
                deleted_objects.add(object_id)
                if record_object_history and object_id not in object_history_deleted:
                    entry = copy.deepcopy(obj)
                    entry["at"] = open_time
                    object_history_out.append(entry)
                    object_history_deleted.add(object_id)
                continue
            if object_id in deleted_objects:
                raise ChartError(
                    f"object {object_id!r} was deleted and cannot be re-emitted in the same session"
                )
            existing = objects_out.get(object_id)
            merged = dict(obj)
            merged["firstSeenAt"] = existing["firstSeenAt"] if existing else open_time
            merged["lastSeenAt"] = open_time
            objects_out[object_id] = merged
            if record_object_history and object_history_last.get(object_id) != obj:
                entry = copy.deepcopy(obj)
                entry["at"] = open_time
                entry["firstSeenAt"] = merged["firstSeenAt"]
                object_history_out.append(entry)
                object_history_last[object_id] = copy.deepcopy(obj)
        per_kind: dict[str, int] = {}
        for order, kind in enumerate(kinds):
            count = per_kind.get(kind, 0)
            per_kind[kind] = count + 1
            event_id = f"{kind}@{open_time}"
            if count > 0:
                event_id = f"{event_id}#{count + 1}"
            events_out.append(
                {
                    "id": event_id,
                    "kind": kind,
                    "order": order,
                    "anchorTime": open_time,
                    "observedAt": close_time,
                    "confirmedAt": close_time,
                    "state": phase,
                    # Copy: meta is shared through the _prepared_study cache.
                    "marker": copy.deepcopy(marker_by_kind.get(kind)),
                }
            )
        last_open_time = open_time

    return {
        "state": state,
        "consumedCount": consumed_count + (len(bars) - step_from),
        "lastOpenTime": last_open_time,
        "series": series_out,
        "events": events_out,
        "objects": list(objects_out.values()),
        "objectHistory": object_history_out,
        "candleColors": candle_colors,
        "phase": phase,
    }


def run_session(
    source: str,
    params: Any,
    bars: Any,
    *,
    start_state: Any = None,
    consumed_count: int = 0,
    step_from: int = 0,
    object_registry: Any = None,
    record_object_history: bool = False,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Fold bars into a chart study session and return series/events/state.

    ``object_registry`` 是上一段累积的对象集合（按 id）；增量调用要传回上一次的 ``objects``，
    否则本段只会返回「本段出现过」的对象。
    """
    if timeout is None:
        timeout = DEFAULT_TIMEOUT
    code, meta = _prepared_study(source)
    _validate_bars(bars)
    if isinstance(consumed_count, bool) or not isinstance(consumed_count, int) or consumed_count < 0:
        raise ChartError("consumed_count must be a non-negative int")
    if isinstance(step_from, bool) or not isinstance(step_from, int) or not 0 <= step_from <= len(bars):
        raise ChartError("step_from must be an int in 0..len(bars)")
    if start_state is not None and consumed_count == 0:
        raise ChartError("start_state requires consumed_count > 0")
    if start_state is None and consumed_count > 0:
        raise ChartError("consumed_count > 0 requires start_state")
    if step_from > consumed_count:
        raise ChartError(
            f"step_from ({step_from}) must not exceed consumed_count ({consumed_count})"
        )
    if start_state is not None:
        _validate_state(start_state)
    resolved = _resolve_params(params, meta)
    return _run_with_timeout(
        _execute_session,
        code,
        resolved,
        bars,
        meta,
        start_state,
        consumed_count,
        step_from,
        "confirmed",
        object_registry,
        record_object_history,
        timeout=timeout,
    )


def preview_bar(
    source: str,
    params: Any,
    close_state: Any,
    bars: Any,
    *,
    varip_state: Any = None,
    object_registry: Any = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """未收盘 bar 的预览计算（AC-10）。

    语义：
    - 从**上次收盘的状态** ``close_state`` 出发只跑最后一根 bar，``ctx["phase"] = "preview"``，
      产出的事件 ``state="preview"``、``confirmedAt=None``；
    - 返回的 ``state`` 是**预览态**，调用方不得当收盘态提交——同一根 bar 的下一次修订再用
      原来的 ``close_state`` 重算，普通 ``var`` 因此自然回滚到上次收盘；
    - ``varip`` 变量在同一根 bar 内延续：把上一次预览返回的 ``varip`` 原样传回，
      宿主在计算前把它注入 ``state["__varip"]``；
    - 调用方用新的预览结果整体替换旧的预览层（旧信号随之撤回）。
    """
    if timeout is None:
        timeout = DEFAULT_TIMEOUT
    code, meta = _prepared_study(source)
    _validate_bars(bars)
    if close_state is None:
        raise ChartError("preview_bar requires the state after the last confirmed bar")
    _validate_state(close_state)
    if len(bars) < 1:
        raise ChartError("preview_bar requires at least one bar")
    if varip_state is not None:
        if not isinstance(varip_state, dict):
            raise ChartError("varip_state must be an object")
        close_state = dict(close_state)
        close_state["__varip"] = dict(varip_state)
        # 调用方传回的 varip 属于「当前这根 bar」：把 bar 标识一并前移，
        # 脚本才不会在第二次修订时把它当成新 bar 重置掉。
        close_state["__varipBar"] = bars[-1]["openTime"]
    resolved = _resolve_params(params, meta)
    result = _run_with_timeout(
        _execute_session,
        code,
        resolved,
        bars,
        meta,
        close_state,
        len(bars) - 1,
        len(bars) - 1,
        "preview",
        object_registry,
        timeout=timeout,
    )
    result["committed"] = False
    result["varip"] = result["state"].get("__varip")
    return result


# ---------------------------------------------------------------------------
# Synthetic dry-run bars


def _synthetic_bars(count: int) -> list[dict[str, str]]:
    rng = random.Random(42)
    price = 100.0
    bars: list[dict[str, str]] = []
    start = datetime(2026, 1, 1)
    for i in range(count):
        drift = (i % 9 - 4) * 0.18
        price = max(1.0, price + rng.uniform(-1.6, 1.6) + drift)
        high = price + rng.uniform(0.05, 0.9)
        low = max(0.5, price - rng.uniform(0.05, 0.9))
        open_time = (start + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        close_time = (start + timedelta(minutes=5 * i + 5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        bars.append(
            {
                "openTime": open_time,
                "closeTime": close_time,
                "open": f"{price - drift:.6f}",
                "high": f"{high:.6f}",
                "low": f"{low:.6f}",
                "close": f"{price:.6f}",
                "volume": f"{rng.uniform(100, 10000):.6f}",
            }
        )
    return bars


# ---------------------------------------------------------------------------
# Public validation


def validate_source(source: str) -> dict[str, Any]:
    """Structural validation + synthetic dry-run. Never raises; returns a result dict."""
    try:
        return _validate_source(source)
    except ChartError as ex:
        return {"status": "FAILED", "error": str(ex), "meta": None}
    except RecursionError:
        return {"status": "FAILED", "error": "chart study source hit recursion limit", "meta": None}


def _validate_source(source: str) -> dict[str, Any]:
    code, meta = _prepared_study(source)

    # Dry-run on synthetic bars with default params so runtime errors surface
    # at validate time, through the same sandboxed runner as run_session.
    bar_count = min(meta["warmup"] + 60, MAX_DRY_RUN_BARS)
    bars = _synthetic_bars(bar_count)
    params = {p["key"]: p["default"] for p in meta["params"]}
    result = _run_with_timeout(
        _execute_session, code, params, bars, meta, None, 0, 0,
        timeout=DEFAULT_TIMEOUT,
    )
    if result["state"] is not None:
        _validate_state(result["state"])
    # Deep copy: the cached meta must never be handed to external callers who
    # could mutate it (see _prepared_study).
    return {"status": "OK", "error": None, "meta": copy.deepcopy(meta)}


# ---------------------------------------------------------------------------
# Worker environment / process isolation


def worker_environment(base_env: dict[str, str] | None = None, python_path: str | None = None) -> dict[str, str]:
    """Build the environment for a chart worker from an allowlist only.

    Everything not in ``_WORKER_ENV_ALLOWLIST`` — notably ``PG_DSN`` and any
    ``TRADEPULSE_*`` trading/database configuration — is dropped, so the chart
    worker can never read it.
    """
    source = dict(os.environ if base_env is None else base_env)
    env = {key: source[key] for key in _WORKER_ENV_ALLOWLIST if key in source}
    if python_path is None:
        python_path = str(_PACKAGE_PARENT)
    env["PYTHONPATH"] = python_path
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def apply_worker_rlimits() -> None:
    """Cap the worker's address space on POSIX.

    Windows has no ``resource`` module; there the cap is skipped silently and
    container/job-object limits are the backstop. Shared with the indicator
    worker (``tradepulse_runtime.indicator_compute``) so both chart channels
    enforce the same memory ceiling.
    """
    try:
        import resource
    except ImportError:
        return
    try:
        resource.setrlimit(
            resource.RLIMIT_AS, (WORKER_MAX_AS_BYTES, WORKER_MAX_AS_BYTES)
        )
    except (OSError, ValueError):
        pass


def _worker_command() -> list[str]:
    return [sys.executable, "-X", "utf8", "-m", "tradepulse_runtime.chart_compute"]


def run_isolated(request: Any, *, timeout: float = 30.0, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Run one CLI request in a fresh worker process; return its JSON result.

    User errors (``ChartError`` from the worker) are re-raised from the
    worker's stderr JSON. Internal failures raise ``ChartError`` naming the
    exception class without a traceback. A timed-out worker is killed and
    reaped, leaving no child process behind.
    """
    if env is None:
        env = worker_environment()
    try:
        payload = json.dumps(request, allow_nan=False)
    except (TypeError, ValueError) as ex:
        raise ChartError(f"chart worker failed: {type(ex).__name__}") from ex
    if len(payload.encode("utf-8")) > MAX_IO_BYTES:
        raise ChartError("chart worker request exceeds the 32MB stdin cap")

    try:
        proc = subprocess.Popen(  # noqa: S603 — fixed argv, no shell
            _worker_command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=str(_PACKAGE_PARENT),
        )
    except OSError as ex:
        raise ChartError(f"chart worker failed: {type(ex).__name__}") from ex

    timed_out = False
    try:
        stdout, stderr = proc.communicate(payload.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired as ex:
        timed_out = True
        proc.kill()
        proc.wait()
        raise ChartError(f"chart study worker timed out after {timeout}s") from ex
    except BaseException as ex:  # noqa: BLE001 — make sure the worker never leaks
        proc.kill()
        proc.wait()
        raise ChartError(f"chart worker failed: {type(ex).__name__}") from ex
    finally:
        if not timed_out and proc.poll() is None:
            # Defensive reap: the worker spawns no children, so this cannot
            # strand grandchildren.
            proc.kill()
            proc.wait()

    if len(stdout) > MAX_IO_BYTES:
        raise ChartError("chart worker output exceeds the 32MB cap")
    if proc.returncode == 0:
        try:
            return json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as ex:
            raise ChartError(f"chart worker failed: {type(ex).__name__}") from ex

    message = None
    try:
        message = json.loads(stderr.decode("utf-8")).get("message")
    except (UnicodeDecodeError, json.JSONDecodeError):
        message = None
    if proc.returncode in (1, 2) and isinstance(message, str):
        raise ChartError(message)
    # Crash / signal / non-JSON stderr: never surface a traceback.
    raise ChartError(f"chart worker failed: WorkerExit({proc.returncode})")


# ---------------------------------------------------------------------------
# CLI fallback (mirrors tradepulse_runtime.indicator_compute.__main__)


def _read_stdin_capped() -> bytes:
    return sys.stdin.buffer.read(MAX_IO_BYTES + 1)


def _cli() -> int:
    apply_worker_rlimits()
    raw = _read_stdin_capped()
    if len(raw) > MAX_IO_BYTES:
        print(
            json.dumps({"message": "stdin exceeds the 32MB cap"}),
            file=sys.stderr,
        )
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
        if mode == "preview":
            result = preview_bar(
                payload["sourceText"],
                payload.get("params"),
                payload.get("closeState"),
                payload["bars"],
                varip_state=payload.get("varipState"),
                object_registry=payload.get("objectRegistry"),
                timeout=float(payload.get("timeout", DEFAULT_TIMEOUT)),
            )
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if mode == "compute":
            result = run_session(
                payload["sourceText"],
                payload.get("params"),
                payload["bars"],
                start_state=payload.get("startState"),
                consumed_count=int(payload.get("consumedCount", 0)),
                step_from=int(payload.get("stepFrom", 0)),
                object_registry=payload.get("objectRegistry"),
                record_object_history=bool(payload.get("recordObjectHistory", False)),
                timeout=float(payload.get("timeout", DEFAULT_TIMEOUT)),
            )
            print(json.dumps(result, ensure_ascii=False))
            return 0
        raise ChartError(f"unknown mode: {mode}")
    except KeyError as ex:
        print(json.dumps({"message": f"missing field {ex}"}), file=sys.stderr)
        return 2
    except ChartError as ex:
        print(json.dumps({"message": str(ex)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except RecursionError:
        print(json.dumps({"message": "source too deeply nested"}), file=sys.stderr)
        return 1
    except Exception as ex:  # noqa: BLE001 — CLI fallback: fixed text, no traceback
        print(
            json.dumps({"message": f"runtime internal error: {ex.__class__.__name__}"}),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
