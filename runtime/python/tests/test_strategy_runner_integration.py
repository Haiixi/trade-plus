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
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    INSERT INTO strategies (
                        public_id, user_id, name, asset_class,
                        instrument_id, interval, status
                    )
                    SELECT gen_random_uuid(), u.id, 'pytest-perm-assert', 'CRYPTO',
                           'SMOKE:PERM', '1h', 'PAUSED'
                    FROM users u
                    LIMIT 1
                    RETURNING id
                    """
                )
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    pytest.skip("no users row for dummy strategy")
                strategy_id = row[0]
                cur.execute("SET ROLE runtime_sandbox")
            except Exception as exc:  # noqa: BLE001
                conn.rollback()
                pytest.skip(f"SET ROLE runtime_sandbox not permitted: {exc}")
            # 预期失败的语句会让事务进入中止状态：用保存点包住，回滚到保存点后才能继续
            cur.execute("SAVEPOINT perm_probe")
            with pytest.raises(Exception):
                cur.execute("SELECT 1 FROM users LIMIT 1")
            cur.execute("ROLLBACK TO SAVEPOINT perm_probe")
            cur.execute(
                """
                INSERT INTO signals (
                    strategy_id, book_id, instrument_id, interval,
                    side, strength, bar_time, payload, runner_id
                ) VALUES (
                    %s, NULL, 'SMOKE:PERM', '1h',
                    'BUY', 1, '1970-01-01T00:00:00Z', '{}'::jsonb, 'pytest-perm'
                )
                """,
                (strategy_id,),
            )
            cur.execute("RESET ROLE")
            conn.rollback()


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
                SELECT s.id AS strategy_id, sub.instrument_id, sub.interval
                FROM strategy_subscriptions sub
                JOIN strategies s ON s.id = sub.strategy_id
                JOIN LATERAL (
                  SELECT source_text FROM strategy_versions
                  WHERE strategy_id = s.id ORDER BY version_no DESC LIMIT 1
                ) sv ON TRUE
                WHERE s.status = 'ACTIVE'
                  AND sub.status = 'ACTIVE'
                  AND sv.source_text LIKE '%%up-bar%%'
                ORDER BY sub.id DESC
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
