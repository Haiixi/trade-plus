"""Load strategy source and execute on_bar with a wall-clock timeout."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from tradepulse_runtime.analysis import core_prelude
from tradepulse_runtime.strategy_runner.sdk import normalize_signal

_DEFAULT_TIMEOUT = float(os.environ.get("EXEC_TIMEOUT", "2"))
_REBUILD_TIMEOUT_ENV = "STATE_REBUILD_TIMEOUT_SEC"
_DEFAULT_REBUILD_TIMEOUT = 30.0
_CORE_PRELUDE = core_prelude()

logger = logging.getLogger(__name__)


def _executable_source(source: str) -> str:
    """User strategy source plus the shared, import-free analysis core."""
    return _CORE_PRELUDE + "\n" + source

# (strategy_id, source_hash) → module namespace (keeps module-level state across bars)
_cache_lock = threading.Lock()
_module_cache: dict[tuple[int, str], dict[str, Any]] = {}


@dataclass
class _LiveState:
    """Event-ordered live namespace for one (strategy, source, instrument, interval)."""

    namespace: dict[str, Any]
    last_open_time: datetime
    clean: bool


# (strategy_id, source_hash, instrument_id, interval) → event-ordered live state
_live_states: dict[tuple[int, str, str, str], _LiveState] = {}
# Per-key lock so same-key events serialize without blocking other keys.
_live_locks: dict[tuple[int, str, str, str], threading.Lock] = {}


def source_hash(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def clear_module_cache() -> None:
    """Drop all cached strategy modules and event-ordered live states."""
    with _cache_lock:
        _module_cache.clear()
        _live_states.clear()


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


def _run_timed(
    fn: Callable[..., Any],
    *args: Any,
    timeout_s: float,
    pool: ThreadPoolExecutor | None = None,
) -> Any:
    """Run ``fn(*args)`` in a worker thread with a wall-clock timeout."""
    own_pool = pool is None
    pool = pool or ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(fn, *args)
        try:
            return future.result(timeout=timeout_s)
        except FuturesTimeoutError as exc:
            raise TimeoutError(
                f"strategy execution exceeded timeout of {timeout_s}s"
            ) from exc
    finally:
        if own_pool:
            pool.shutdown(wait=False, cancel_futures=True)


def _parse_event_open_time(value: str | datetime) -> datetime:
    """Parse a bar open_time (ISO string or datetime) into an aware UTC datetime."""
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _event_key(
    event_ctx: dict[str, Any],
) -> tuple[datetime, str, str]:
    bar = event_ctx.get("bar") or {}
    raw_time = bar.get("open_time") or bar.get("openTime")
    if raw_time is None:
        raise ValueError("event_ctx['bar'] must carry open_time")
    return (
        _parse_event_open_time(raw_time),
        str(event_ctx.get("instrument_id") or ""),
        str(event_ctx.get("interval") or ""),
    )


def _live_lock(key: tuple[int, str, str, str]) -> threading.Lock:
    with _cache_lock:
        lock = _live_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _live_locks[key] = lock
        return lock


def invalidate_live_state(
    strategy_id: int, instrument_id: str, interval: str
) -> int:
    """
    Mark every live state under ``(strategy_id, *, instrument_id, interval)``
    dirty so the next event rebuilds instead of taking the fast path.

    The engine calls this after ``on_bar`` already advanced/mutated state but
    persisting the batch of signals failed: retrying the same event must
    recompute and re-emit, not hit the clean same-time no-op. Idempotent;
    returns the number of live-state keys marked dirty.
    """
    with _cache_lock:
        keys = [
            key
            for key in _live_states
            if key[0] == strategy_id and key[2:] == (instrument_id, interval)
        ]
    marked = 0
    for key in keys:
        lock = _live_lock(key)
        with lock:
            with _cache_lock:
                state = _live_states.get(key)
                if state is not None:
                    state.clean = False
                    marked += 1
    return marked


def _rebuild_namespace(
    source: str,
    event_ctx: dict[str, Any],
    warmup_ctx_factory: Callable[[], Iterable[dict[str, Any]]],
    *,
    timeout_s: float,
) -> tuple[dict[str, Any], Any]:
    """
    Replay ``source`` over the warmup window, then evaluate the event bar.

    Every step (``exec`` and each ``on_bar``) gets at most ``timeout_s``; the
    whole rebuild also gets ``STATE_REBUILD_TIMEOUT_SEC`` (default 30s) of
    wall-clock budget. Returns the draft namespace and the event bar's raw
    ``on_bar`` result.
    """
    budget = float(os.environ.get(_REBUILD_TIMEOUT_ENV, str(_DEFAULT_REBUILD_TIMEOUT)))
    deadline = time.monotonic() + budget

    def step_timeout() -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"strategy state rebuild exceeded {budget}s budget"
            )
        return min(timeout_s, remaining)

    namespace: dict[str, Any] = {"__name__": "strategy_module"}
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        _run_timed(
            exec, _CORE_PRELUDE, namespace, timeout_s=step_timeout(), pool=pool
        )  # noqa: S102
        _run_timed(exec, source, namespace, timeout_s=step_timeout(), pool=pool)  # noqa: S102
        for ctx in warmup_ctx_factory():
            try:
                _run_timed(
                    _call_on_bar, namespace, ctx, timeout_s=step_timeout(), pool=pool
                )
            except TimeoutError:
                raise
            except Exception as exc:  # noqa: BLE001
                # Early prefixes may legitimately lack history (e.g. an indicator
                # series is still empty), so a failed warmup step must not abort the
                # replay. The event step below still surfaces strategy failures.
                logger.debug("warmup on_bar failed (ignored): %s", exc)
        raw = _run_timed(
            _call_on_bar, namespace, event_ctx, timeout_s=step_timeout(), pool=pool
        )
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return namespace, raw


def run_on_bar_window(
    source: str,
    event_ctx: dict[str, Any],
    warmup_ctx_factory: Callable[[], Iterable[dict[str, Any]]],
    *,
    strategy_id: int | None = None,
    timeout: float | None = None,
    previous_open_time: str | datetime | None = None,
) -> dict[str, Any] | None:
    """
    Event-ordered ``on_bar``: keep state only for bars that arrive in order.

    Unlike :func:`run_on_bar` (unchanged: namespace cached by strategy/source
    only), live state is tracked per ``(strategy_id, source_hash,
    instrument_id, interval)`` together with the last processed
    ``bar.open_time``:

    * duplicate notification of the last processed bar → ``None``; the
      strategy is not re-run, so state never accumulates twice;
    * on-time bar whose persisted predecessor matches the last processed bar
      → ``on_bar(event_ctx)`` once on the live namespace, keeping incremental
      module-level state (the fast path never builds warmup ctxs);
    * first event, dirty state (previous exception or failed persist), late bar
      (``event_time < last_open_time``), notification that skipped an already
      persisted bar (``previous_open_time`` ≠ last processed bar) or unknown
      predecessor (``previous_open_time is None``) → rebuild: a fresh
      namespace ``exec``s ``source`` once, replays every ctx yielded by
      ``warmup_ctx_factory()`` in order (return values discarded), then
      evaluates ``event_ctx``. The fresh namespace is installed when this
      event is the first one or is not late; a late replay leaves the old live
      state in place but marks it dirty so the next on-time event rebuilds and
      folds the late bar in. A dirty retry of the same event installs the
      rebuilt namespace at equal ``open_time``, so a further duplicate
      notification is again a clean same-time no-op instead of re-emitting.

    ``previous_open_time`` is the ``open_time`` of the bar persisted directly
    before the event bar (as the event's window sees history). It gates the
    fast path: without it (or when it disagrees with ``last_open_time``) the
    engine cannot prove the strategy saw every preceding bar, so the event is
    rebuilt from history instead of reusing possibly stale module state.

    ``warmup_ctx_factory`` is called at most once and only when a rebuild is
    needed. A late bar can therefore emit a signal (it is re-evaluated with
    the history it actually had), while duplicate notifications cannot.

    Raises:
        ValueError: if ``on_bar`` is missing or not callable, or the event
            bar carries no ``open_time``.
        TimeoutError: if a single step exceeds ``timeout`` or the rebuild
            exceeds ``STATE_REBUILD_TIMEOUT_SEC`` (default 30s).
        Exception: any exception raised by user code (propagated; live state
            is marked dirty).
    """
    timeout_s = _DEFAULT_TIMEOUT if timeout is None else float(timeout)
    digest = source_hash(_executable_source(source))
    event_time, instrument_id, interval = _event_key(event_ctx)
    predecessor = (
        None
        if previous_open_time is None
        else _parse_event_open_time(previous_open_time)
    )

    if strategy_id is None:
        _, raw = _rebuild_namespace(
            source, event_ctx, warmup_ctx_factory, timeout_s=timeout_s
        )
        return normalize_signal(raw)

    key = (strategy_id, digest, instrument_id, interval)
    lock = _live_lock(key)
    with lock:
        with _cache_lock:
            state = _live_states.get(key)

        if state is not None and state.clean:
            if event_time == state.last_open_time:
                return None
            if event_time > state.last_open_time:
                if predecessor is None:
                    logger.debug(
                        "rebuild %s %s %s: predecessor unknown for event %s",
                        strategy_id,
                        instrument_id,
                        interval,
                        event_time,
                    )
                elif predecessor != state.last_open_time:
                    logger.debug(
                        "rebuild %s %s %s: notification skipped persisted predecessor "
                        "%s (last processed %s) before event %s",
                        strategy_id,
                        instrument_id,
                        interval,
                        predecessor,
                        state.last_open_time,
                        event_time,
                    )
                else:
                    try:
                        raw = _run_timed(
                            _call_on_bar,
                            state.namespace,
                            event_ctx,
                            timeout_s=timeout_s,
                        )
                    except Exception:
                        with _cache_lock:
                            state.clean = False
                        raise
                    with _cache_lock:
                        state.last_open_time = event_time
                        state.clean = True
                    return normalize_signal(raw)
            elif event_time < state.last_open_time:
                logger.debug(
                    "rebuild %s %s %s: late event %s < last processed %s",
                    strategy_id,
                    instrument_id,
                    interval,
                    event_time,
                    state.last_open_time,
                )

        try:
            namespace, raw = _rebuild_namespace(
                source, event_ctx, warmup_ctx_factory, timeout_s=timeout_s
            )
        except Exception:
            with _cache_lock:
                if state is not None:
                    state.clean = False
            raise
        # The rebuilt namespace is exactly as-of ``event_time``. Install it when
        # the event is not late; equal time means a dirty retry (e.g. the prior
        # insert failed), and adopting the rebuild keeps the next duplicate
        # notification a clean same-time no-op instead of re-emitting.
        if state is None or event_time >= state.last_open_time:
            with _cache_lock:
                stale = [
                    k
                    for k in _live_states
                    if k[0] == strategy_id
                    and k[2:] == (instrument_id, interval)
                    and k[1] != digest
                ]
                for stale_key in stale:
                    del _live_states[stale_key]
                _live_states[key] = _LiveState(namespace, event_time, True)
        else:
            with _cache_lock:
                state.clean = False
        return normalize_signal(raw)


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
