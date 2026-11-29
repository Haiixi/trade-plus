from __future__ import annotations

from fastapi.testclient import TestClient

from tradepulse_runtime.public_api.store import (
    REQUIRED_SCHEMA_VERSIONS,
    REQUIRED_TABLES,
    missing_schema_versions,
)


def test_health_reports_up(client: TestClient):
    response = client.get("/actuator/health")
    assert response.status_code == 200
    assert response.json() == {"status": "UP"}


def test_health_reports_down_when_database_fails(client: TestClient, store):
    store.ping_error = RuntimeError("database down")
    response = client.get("/actuator/health")
    assert response.status_code == 503
    assert response.json() == {"status": "DOWN"}


def test_health_reports_down_when_migrations_are_missing(client: TestClient, store):
    store.schema_ready_flag = False
    response = client.get("/actuator/health")
    assert response.status_code == 503
    assert response.json() == {"status": "DOWN"}


def test_info_is_empty_like_actuator_default(client: TestClient):
    response = client.get("/actuator/info")
    assert response.status_code == 200
    assert response.json() == {}


def test_missing_schema_versions_detects_gaps_and_unparsable_entries():
    complete = [str(version) for version in sorted(REQUIRED_SCHEMA_VERSIONS)]
    assert missing_schema_versions(complete) == set()
    assert missing_schema_versions(complete[:-1]) == {max(REQUIRED_SCHEMA_VERSIONS)}
    assert missing_schema_versions([]) == set(REQUIRED_SCHEMA_VERSIONS)
    assert missing_schema_versions(["1", "not-a-version", "28"]) == set(
        range(2, max(REQUIRED_SCHEMA_VERSIONS))
    )
    # A later point release does not satisfy the required whole version.
    assert missing_schema_versions(complete[:-1] + ["28.1"]) == {
        max(REQUIRED_SCHEMA_VERSIONS)
    }


def test_required_tables_cover_every_domain():
    for table in (
        "users",
        "instruments",
        "candles",
        "strategies",
        "accounts",
        "orders",
        "agent_chat_sessions",
        "backtest_equity_points",
    ):
        assert table in REQUIRED_TABLES