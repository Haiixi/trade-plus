"""Load strategy source and execute on_bar with a wall-clock timeout."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any

from tradepulse_runtime.strategy_runner.sdk import normalize_signal

_DEFAULT_TIMEOUT = float(os.environ.get("EXEC_TIMEOUT", "2"))


def run_on_bar(
    source: str,
    ctx: dict[str, Any],
    *,
    timeout: float | None = None,
) -> dict[str, Any] | None:
    """
    Exec ``source`` into an isolated namespace, call ``on_bar(ctx)``, normalize result.

    Raises:
        ValueError: if ``on_bar`` is missing or not callable.
        TimeoutError: if execution exceeds ``timeout`` seconds.
        Exception: any exception raised by user code (propagated).
    """
    timeout_s = _DEFAULT_TIMEOUT if timeout is None else float(timeout)
    namespace: dict[str, Any] = {"__name__": "strategy_module"}
    exec(source, namespace)  # noqa: S102 — intentional sandbox eval of user strategy
    on_bar = namespace.get("on_bar")
    if not callable(on_bar):
        raise ValueError("strategy source must define callable on_bar(ctx)")

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(on_bar, ctx)
        try:
            raw = future.result(timeout=timeout_s)
        except FuturesTimeoutError as exc:
            # Do not wait for the runaway thread; container memory limits are the backstop.
            raise TimeoutError(f"on_bar exceeded timeout of {timeout_s}s") from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    return normalize_signal(raw)
