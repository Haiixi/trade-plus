"""Load strategy source and execute on_bar with a wall-clock timeout."""

from __future__ import annotations

import hashlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any

from tradepulse_runtime.analysis import core_prelude
from tradepulse_runtime.strategy_runner.sdk import normalize_signal

_DEFAULT_TIMEOUT = float(os.environ.get("EXEC_TIMEOUT", "2"))
_CORE_PRELUDE = core_prelude()


def _executable_source(source: str) -> str:
    """User strategy source plus the shared, import-free analysis core."""
    return _CORE_PRELUDE + "\n" + source

# (strategy_id, source_hash) → module namespace (keeps module-level state across bars)
_cache_lock = threading.Lock()
_module_cache: dict[tuple[int, str], dict[str, Any]] = {}


def source_hash(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def clear_module_cache() -> None:
    """Drop all cached strategy modules (tests / hot-reload helpers)."""
    with _cache_lock:
        _module_cache.clear()


def _get_cached(strategy_id: int | None, digest: str) -> dict[str, Any] | None:
    if strategy_id is None:
        return None
    with _cache_lock:
        return _module_cache.get((strategy_id, digest))


def _store_cached(strategy_id: int | None, digest: str, namespace: dict[str, Any]) -> None:
    if strategy_id is None:
        return
    with _cache_lock:
        stale = [k for k in _module_cache if k[0] == strategy_id and k[1] != digest]
        for key in stale:
            del _module_cache[key]
        _module_cache[(strategy_id, digest)] = namespace


def _exec_and_call(source: str, namespace: dict[str, Any], ctx: dict[str, Any]) -> Any:
    exec(_CORE_PRELUDE, namespace)  # noqa: S102 — trusted import-free shared core
    exec(source, namespace)  # noqa: S102 — intentional sandbox eval of user strategy
    on_bar = namespace.get("on_bar")
    if not callable(on_bar):
        raise ValueError("strategy source must define callable on_bar(ctx)")
    return on_bar(ctx)


def _call_on_bar(namespace: dict[str, Any], ctx: dict[str, Any]) -> Any:
    on_bar = namespace.get("on_bar")
    if not callable(on_bar):
        raise ValueError("strategy source must define callable on_bar(ctx)")
    return on_bar(ctx)


def run_on_bar(
    source: str,
    ctx: dict[str, Any],
    *,
    strategy_id: int | None = None,
    timeout: float | None = None,
) -> dict[str, Any] | None:
    """
    Call ``on_bar(ctx)`` from ``source``, with wall-clock timeout.

    Caches the module namespace by ``(strategy_id, source_hash)`` so module-level
    state persists across bars. On first load (or source change), ``exec`` and
    ``on_bar`` run in a single timed future; subsequent calls only time ``on_bar``.

    Raises:
        ValueError: if ``on_bar`` is missing or not callable.
        TimeoutError: if execution exceeds ``timeout`` seconds.
        Exception: any exception raised by user code (propagated).
    """
    timeout_s = _DEFAULT_TIMEOUT if timeout is None else float(timeout)
    digest = source_hash(_executable_source(source))
    cached = _get_cached(strategy_id, digest)

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        if cached is not None:
            future = pool.submit(_call_on_bar, cached, ctx)
        else:
            namespace: dict[str, Any] = {"__name__": "strategy_module"}
            future = pool.submit(_exec_and_call, source, namespace, ctx)
        try:
            raw = future.result(timeout=timeout_s)
        except FuturesTimeoutError as exc:
            # Do not wait for the runaway thread; container memory limits are the backstop.
            raise TimeoutError(
                f"strategy execution exceeded timeout of {timeout_s}s"
            ) from exc
        if cached is None:
            _store_cached(strategy_id, digest, namespace)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    return normalize_signal(raw)
