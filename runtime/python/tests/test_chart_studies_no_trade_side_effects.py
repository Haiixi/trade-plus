"""Zero trading side effects for chart studies (result R4, Python half).

Static checks: neither the chart host nor the reference study source may
import trading/database modules or read trading configuration. Dynamic
checks: with recording mocks on every trading write boundary, chart sessions
(batch, incremental, truncated replay) must produce zero calls. A positive
control proves the probes can observe the controlled trading path.
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from uuid import UUID

import tradepulse_runtime.chart_compute as chart_compute_module
from tradepulse_runtime.chart_compute import run_isolated
from tradepulse_runtime.chart_scripts import load_source
from tradepulse_runtime.execution_engine import risk_api, signal_flow
from tradepulse_runtime.execution_engine.risk_api import RiskApiUnavailable
from tradepulse_runtime.execution_engine.signal_flow import client_order_id, handle_signal

from chart_testkit import cached_dataset, run_reference, run_reference_incremental

HOST_PATH = Path(chart_compute_module.__file__).resolve()
REFERENCE_SOURCE = load_source("supertrend_special_patterns")
FORBIDDEN_MODULES = (
    "psycopg",
    "socket",
    "httpx",
    "websockets",
    "urllib",
    "strategy_runner",
    "execution_engine",
)


@pytest.fixture(autouse=True)
def legacy_signal_route(monkeypatch):
    """
    Pin TRADEPULSE_SIGNAL_EXECUTION_ROUTE=legacy for every test here.

    Only the positive controls call handle_signal, but under the default
    "plan" route it returns before touching the DB (ordering now lives in
    the backend plan chain, 需求 §15.3 / D7), so the route is pinned to
    "legacy" for the whole module. The static / env-hygiene tests above are
    unaffected: they assert TRADEPULSE_* names are dropped, not enumerated.
    """
    monkeypatch.setenv("TRADEPULSE_SIGNAL_EXECUTION_ROUTE", "legacy")


# ---------------------------------------------------------------------------
# Static checks


def _imported_modules(source: str) -> set[str]:
    tree = ast.parse(source)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module)
    return names


def test_sources_never_import_trading_modules() -> None:
    for source in (HOST_PATH.read_text(encoding="utf-8"), REFERENCE_SOURCE):
        imported = _imported_modules(source)
        banned = imported.intersection(FORBIDDEN_MODULES)
        assert not banned, banned


def _env_keys_read(source: str) -> set[str]:
    """Names read via os.environ[...] / os.environ.get(...) / os.getenv(...)."""
    tree = ast.parse(source)
    keys = set()

    def key_of(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript):
            base = node.value
            if isinstance(base, ast.Attribute) and base.attr == "environ":
                name = key_of(node.slice)
                if name:
                    keys.add(name)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get":
                base = func.value
                if isinstance(base, ast.Attribute) and base.attr == "environ" and node.args:
                    name = key_of(node.args[0])
                    if name:
                        keys.add(name)
            elif isinstance(func, ast.Attribute) and func.attr == "getenv":
                base = func.value
                if isinstance(base, ast.Name) and base.id == "os" and node.args:
                    name = key_of(node.args[0])
                    if name:
                        keys.add(name)
    return keys


def test_sources_never_read_trading_configuration() -> None:
    host_source = HOST_PATH.read_text(encoding="utf-8")
    # Every environment variable the host reads must be a known safe one;
    # trading/database configuration must never be accessed.
    assert _env_keys_read(host_source) <= {"CHART_EXEC_TIMEOUT", "INDICATOR_EXEC_TIMEOUT"}
    for banned in ("PG_DSN", "TRADEPULSE_"):
        assert not any(
            key == banned or key.startswith(banned) for key in _env_keys_read(host_source)
        )
    # The reference study has no os usage at all.
    assert "os." not in REFERENCE_SOURCE
    assert "environ" not in REFERENCE_SOURCE
    assert "PG_DSN" not in REFERENCE_SOURCE
    assert "TRADEPULSE_" not in REFERENCE_SOURCE


def test_worker_environment_drops_trading_configuration() -> None:
    import os

    base = dict(os.environ)
    base["PG_DSN"] = "postgres://user:secret@db/x"
    base["TRADEPULSE_LIVE_TRADING"] = "1"
    env = chart_compute_module.worker_environment(base)
    assert "PG_DSN" not in env
    assert not any(name.startswith("TRADEPULSE_") for name in env)


# ---------------------------------------------------------------------------
# Probes: recording mocks on all trading write boundaries


def _patched_probes():
    return [
        patch("tradepulse_runtime.strategy_runner.db.insert_signals"),
        patch("tradepulse_runtime.strategy_runner.db.notify_signal_created"),
        patch("tradepulse_runtime.execution_engine.signal_flow.db"),
        patch("tradepulse_runtime.execution_engine.engine.db"),
        patch("tradepulse_runtime.execution_engine.live_broker.place_market_order"),
    ]


def _assert_dataset_produced_trades(result: dict) -> None:
    kinds = {e["kind"] for e in result["events"]}
    assert {"openLong", "closeLong", "openShort", "closeShort"} <= kinds, kinds


def test_chart_sessions_touch_no_trading_boundary() -> None:
    bars = cached_dataset(1500)
    probes = _patched_probes()
    with probes[0] as insert_signals, probes[1] as notify, probes[2] as flow_db, \
            probes[3] as engine_db, probes[4] as place_order:
        # Batch over the whole fixed dataset.
        batch = run_reference(bars)
        _assert_dataset_produced_trades(batch)

        # Incremental continuation over the last 500 bars.
        head = run_reference(bars[:1000])
        checkpoint = head["state"]
        _, _, series, events = run_reference_incremental(
            bars, start_index=1000, checkpoint=checkpoint, consumed_count=1000
        )
        assert series["hl2"]
        incremental_kinds = {e["kind"] for e in events}
        assert incremental_kinds, "incremental tail produced no events"

        # Truncated replay plus one subprocess call on the same input.
        truncated = run_reference(bars[:300])
        assert truncated["events"]
        request = {
            "mode": "compute",
            "sourceText": REFERENCE_SOURCE,
            "params": None,
            "startState": None,
            "consumedCount": 0,
            "stepFrom": 0,
            "bars": bars[:120],
        }
        isolated = run_isolated(request, timeout=60.0)
        assert isolated["events"]

        insert_signals.assert_not_called()
        notify.assert_not_called()
        # Module-level probes replace a whole MODULE with one MagicMock: the
        # parent mock's own assert_not_called() would pass even if an
        # attribute (e.g. flow_db.insert_signal_order(...)) had been called,
        # so the evidence is the complete call list being empty.
        assert flow_db.mock_calls == []
        assert engine_db.mock_calls == []
        place_order.assert_not_called()


def test_worker_subprocess_environment_has_no_trading_secrets() -> None:
    import json
    import os
    import subprocess
    import sys

    base = dict(os.environ)
    base["PG_DSN"] = "postgres://user:secret@db/x"
    base["TRADEPULSE_TOKEN"] = "abc"
    env = chart_compute_module.worker_environment(base)
    proc = subprocess.run(
        [sys.executable, "-c", "import os,json;print(json.dumps(sorted(os.environ)))"],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    names = json.loads(proc.stdout)
    assert "PG_DSN" not in names
    assert not any(name.startswith("TRADEPULSE_") for name in names)


# ---------------------------------------------------------------------------
# Positive controls: the same probe type observes the controlled trading path


def _paper_signal():
    bar = datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc)
    return {
        "id": 1,
        "strategy_id": 10,
        "instrument_id": "BTCUSDT",
        "interval": "1h",
        "side": "BUY",
        "bar_time": bar,
    }, bar


@contextmanager
def _risk_allowed():
    """Patch the signal-flow risk gate to an allowed verdict.

    handle_signal now consults the Java risk-limit service before inserting an
    order (fail-closed). The positive controls only prove that the probes
    observe the controlled trading path, so the client is mocked to allowed and
    the module-level throttle cache is isolated around each test.
    """
    signal_flow._RISK_SKIP_CACHE.clear()
    signal_flow._RISK_BLOCK_LOGGED.clear()
    with patch("tradepulse_runtime.execution_engine.signal_flow.risk_api") as mock_risk:
        mock_risk.RiskApiUnavailable = RiskApiUnavailable
        mock_risk.base_url.return_value = risk_api.DEFAULT_BASE_URL
        mock_risk.evaluate_order.return_value = {"allowed": True, "checks": []}
        try:
            yield mock_risk
        finally:
            signal_flow._RISK_SKIP_CACHE.clear()
            signal_flow._RISK_BLOCK_LOGGED.clear()


def test_positive_control_module_probe_sees_insert_signal_order():
    # The module-level probe used above replaces a whole module; this proves
    # the SAME probe type observes a write that only touches an attribute of
    # the module (the parent mock itself is never called as a function).
    conn = MagicMock()
    pub = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    acct = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    signal, _bar = _paper_signal()
    with _risk_allowed(), patch(
        "tradepulse_runtime.execution_engine.signal_flow.db"
    ) as flow_db:
        flow_db.load_strategy.return_value = {
            "id": 10,
            "public_id": pub,
            "user_id": 7,
            "asset_class": "CRYPTO",
            "status": "ACTIVE",
            "execution_json": {
                "mode": "PAPER",
                "accountPublicId": str(acct),
                "qty": "0.5",
            },
        }
        flow_db.load_account_by_public_id.return_value = {
            "id": 99,
            "public_id": acct,
            "user_id": 7,
            "mode": "PAPER",
            "asset_class": "CRYPTO",
        }
        flow_db.load_candle_close.return_value = Decimal("42000")
        flow_db.load_risk_block.return_value = None
        flow_db.insert_signal_order.return_value = True

        handle_signal(conn, signal)

        assert any("insert_signal_order" in str(c) for c in flow_db.mock_calls)


def test_positive_control_paper_path_inserts_signal_order():
    conn = MagicMock()
    pub = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    acct = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    signal, bar = _paper_signal()
    with _risk_allowed(), patch(
        "tradepulse_runtime.execution_engine.signal_flow.db"
    ) as mock_db:
        mock_db.load_strategy.return_value = {
            "id": 10,
            "public_id": pub,
            "user_id": 7,
            "asset_class": "CRYPTO",
            "status": "ACTIVE",
            "execution_json": {
                "mode": "PAPER",
                "accountPublicId": str(acct),
                "qty": "0.5",
            },
        }
        mock_db.load_account_by_public_id.return_value = {
            "id": 99,
            "public_id": acct,
            "user_id": 7,
            "mode": "PAPER",
            "asset_class": "CRYPTO",
        }
        mock_db.load_candle_close.return_value = Decimal("42000")
        mock_db.load_risk_block.return_value = None
        mock_db.insert_signal_order.return_value = True

        handle_signal(conn, signal)

        mock_db.insert_signal_order.assert_called_once()
        kwargs = mock_db.insert_signal_order.call_args.kwargs
        assert kwargs["side"] == "BUY"
        assert kwargs["client_order_id"] == client_order_id(pub, bar)


def test_positive_control_runner_db_probes_record_calls():
    conn = MagicMock()
    row = {
        "strategy_id": 10,
        "instrument_id": "BTCUSDT",
        "interval": "1h",
        "side": "BUY",
        "bar_time": datetime(2026, 8, 10, 12, 0, 0, tzinfo=timezone.utc),
    }
    with patch(
        "tradepulse_runtime.strategy_runner.db.insert_signals", return_value=1
    ) as mock_insert, patch(
        "tradepulse_runtime.strategy_runner.db.notify_signal_created"
    ) as mock_notify:
        from tradepulse_runtime.strategy_runner import db as strategy_db

        assert strategy_db.insert_signals(conn, [row]) == 1
        strategy_db.notify_signal_created(conn, [{"strategyId": 10}])
        mock_insert.assert_called_once_with(conn, [row])
        mock_notify.assert_called_once_with(conn, [{"strategyId": 10}])
