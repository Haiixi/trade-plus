"""Integration checks for strategy_runner (require PG_DSN + optional API).

Skip by default when PG_DSN is unset. Marked ``integration``.

  PG_DSN=postgresql://… pytest tests/test_strategy_runner_integration.py -m integration -v
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.integration

PG_DSN = os.environ.get("PG_DSN")


def _skip_no_dsn() -> None:
    if not PG_DSN:
        pytest.skip("PG_DSN unset — integration smoke skipped")


def test_runtime_sandbox_role_or_skip():
    """Document whether runtime_sandbox exists; do not fail the suite if missing."""
    _skip_no_dsn()
    import psycopg

    with psycopg.connect(PG_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'runtime_sandbox'")
            exists = cur.fetchone() is not None
    if not exists:
        pytest.skip(
            "runtime_sandbox role missing — isolation assert SKIPPED pending DBA "
            "(tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql)"
        )
    # Role exists: try SET ROLE from a privileged/app connection if same DSN allows it
    with psycopg.connect(PG_DSN) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            try:
                cur.execute("SET ROLE runtime_sandbox")
            except Exception as exc:  # noqa: BLE001
                pytest.skip(f"SET ROLE runtime_sandbox not permitted: {exc}")
            with pytest.raises(Exception):
                cur.execute("SELECT 1 FROM users LIMIT 1")


def test_handle_candle_idempotent_up_bar():
    """In-process: up-bar strategy inserts one BUY; second handle is idempotent."""
    _skip_no_dsn()
    import psycopg
    from psycopg.rows import dict_row

    from tradepulse_runtime.strategy_runner.engine import handle_candle
    from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

    src = '''
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
'''

    with psycopg.connect(PG_DSN, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            # Bind to an existing ACTIVE up-bar strategy, then pick a matching up-bar.
            cur.execute(
                """
                SELECT s.id AS strategy_id, s.instrument_id, s.interval
                FROM strategies s
                JOIN LATERAL (
                  SELECT source_text FROM strategy_versions
                  WHERE strategy_id = s.id ORDER BY version_no DESC LIMIT 1
                ) sv ON TRUE
                WHERE s.status = 'ACTIVE'
                  AND sv.source_text LIKE '%%up-bar%%'
                ORDER BY s.id DESC
                LIMIT 1
                """
            )
            strat = cur.fetchone()
            if not strat:
                pytest.skip(
                    "no ACTIVE up-bar strategy in DB — run scripts/smoke_p2_signal.py first"
                )
            strategy_id = int(strat["strategy_id"])
            instrument_id = strat["instrument_id"]
            interval = strat["interval"]

            cur.execute(
                """
                SELECT open_time
                FROM candles
                WHERE instrument_id = %s AND interval = %s AND close > open
                ORDER BY open_time DESC
                LIMIT 1
                """,
                (instrument_id, interval),
            )
            bar = cur.fetchone()
            if not bar:
                pytest.skip(f"no up-bar candles for {instrument_id} {interval}")
            open_time = bar["open_time"]

            cur.execute(
                """
                SELECT COUNT(*) AS n FROM signals
                WHERE strategy_id = %s AND instrument_id = %s
                  AND interval = %s AND bar_time = %s
                """,
                (strategy_id, instrument_id, interval, open_time),
            )
            before = int(cur.fetchone()["n"])

        registry = StrategyRegistry()
        registry.refresh(conn)
        handle_candle(
            conn,
            registry,
            instrument_id,
            interval,
            open_time,
            runner_id="pytest-integration",
        )
        handle_candle(
            conn,
            registry,
            instrument_id,
            interval,
            open_time,
            runner_id="pytest-integration",
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) AS n FROM signals
                WHERE strategy_id = %s AND instrument_id = %s
                  AND interval = %s AND bar_time = %s
                """,
                (strategy_id, instrument_id, interval, open_time),
            )
            after = int(cur.fetchone()["n"])

    # First handle may insert; second must not increase the count.
    assert after == max(before, 1)
    assert after == before or (before == 0 and after == 1)
