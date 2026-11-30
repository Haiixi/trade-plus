"""Regression tests for the psycopg 3 notify-wait used by execution_engine.main.

Skip by default when PG_DSN is unset. Marked ``integration``.

  PG_DSN=postgresql://… pytest tests/test_execution_notify_wait.py -v

Locks in the semantics of ``Connection.notifies(timeout=…)`` as used in the
worker main loop: notifications are received while waiting, and the call
returns normally on timeout. LISTEN/NOTIFY only — no tables are written.
"""

from __future__ import annotations

import os
import time

import pytest

from tradepulse_runtime.execution_engine import db

pytestmark = pytest.mark.integration

PG_DSN = os.environ.get("PG_DSN")
CHANNEL = "tradepulse_test_notify"


def _skip_no_dsn() -> None:
    if not PG_DSN:
        pytest.skip("PG_DSN unset — integration smoke skipped")


def test_notifies_receives_payload_like_main_loop() -> None:
    """Same pattern as execution_engine.main: for n in conn.notifies(timeout=…)."""
    _skip_no_dsn()

    with db.connect() as listen_conn, db.connect() as notify_conn:
        listen_conn.autocommit = True
        notify_conn.autocommit = True
        with listen_conn.cursor() as cur:
            cur.execute(f"LISTEN {CHANNEL}")
        try:
            with notify_conn.cursor() as cur:
                cur.execute("SELECT pg_notify(%s, %s)", (CHANNEL, "hello-main-loop"))

            received = []
            # Exactly the main-loop pattern under test.
            for n in listen_conn.notifies(timeout=3):
                received.append(n)
                break

            assert len(received) == 1
            assert received[0].channel == CHANNEL
            assert received[0].payload == "hello-main-loop"
        finally:
            with listen_conn.cursor() as cur:
                cur.execute(f"UNLISTEN {CHANNEL}")


def test_notifies_returns_empty_on_timeout() -> None:
    """With no notify pending, notifies(timeout) must return promptly and empty."""
    _skip_no_dsn()

    with db.connect() as conn:
        conn.autocommit = True
        start = time.monotonic()
        received = list(conn.notifies(timeout=0.3))
        elapsed = time.monotonic() - start

        assert received == []
        assert 0.3 <= elapsed < 1.5, elapsed
