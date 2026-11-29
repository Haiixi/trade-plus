"""Executable bridge between the Java contract inventory and the Python app.

Every Java HTTP mapping must be classified as implemented or as an entry in
``backlog.json``. Moving an endpoint means deleting its backlog entry, so the
checklist shrinks as functionality lands and cannot silently drift.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.main import create_app

SECRET = "test-secret-at-least-32-chars-long!!"
INVENTORY = Path("pir/2026-11-24-001-java-to-python/evidence/api-contract-inventory.json")
BACKLOG = Path(__file__).with_name("backlog.json")

IMPLEMENTED = {
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/logout-all"),
    ("POST", "/api/v1/auth/change-password"),
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/marketdata/instruments"),
    ("GET", "/api/v1/marketdata/instruments/{instrumentId}"),
    ("GET", "/api/v1/marketdata/categories"),
    ("GET", "/api/v1/marketdata/categories/{categoryId}/instruments"),
    ("GET", "/api/v1/marketdata/candles"),
    ("GET", "/api/v1/custom-indicators"),
    ("GET", "/api/v1/custom-indicators/{publicId}"),
    ("GET", "/api/v1/backtests"),
    ("GET", "/api/v1/backtests/{publicId}"),
    ("POST", "/internal/v1/marketdata/crypto/candles"),
    ("POST", "/internal/v1/marketdata/crypto/checkpoints"),
    ("POST", "/api/v1/marketdata/categories"),
    ("PATCH", "/api/v1/marketdata/categories/{categoryId}"),
    ("DELETE", "/api/v1/marketdata/categories/{categoryId}"),
    ("POST", "/api/v1/marketdata/categories/{categoryId}/instruments"),
    ("DELETE", "/api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId}"),
    ("GET", "/api/v1/watchlists/groups"),
    ("GET", "/api/v1/watchlists/groups/{groupId}/items"),
    ("GET", "/api/v1/strategies"),
    ("GET", "/api/v1/strategies/{publicId}"),
    ("POST", "/api/v1/watchlists/groups"),
    ("PATCH", "/api/v1/watchlists/groups/{groupId}"),
    ("DELETE", "/api/v1/watchlists/groups/{groupId}"),
    ("POST", "/api/v1/watchlists/groups/{groupId}/items"),
    ("DELETE", "/api/v1/watchlists/groups/{groupId}/items/{instrumentId}"),
}

ACTUATOR = {
    ("GET", "/actuator/health"),
    ("GET", "/actuator/info"),
}


def _repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / INVENTORY).exists():
            return parent
    pytest.fail(f"contract inventory not found: {INVENTORY}")


def _java_endpoints() -> set[tuple[str, str]]:
    data = json.loads((_repo_root() / INVENTORY).read_text(encoding="utf-8"))
    assert data["total"] == 100
    return {(entry["method"], entry["path"]) for entry in data["endpoints"]}


def _backlog() -> set[tuple[str, str]]:
    return {tuple(item) for item in json.loads(BACKLOG.read_text(encoding="utf-8"))}


def _openapi_operations(app) -> set[tuple[str, str]]:
    return {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }


def test_python_routes_match_the_documented_implemented_set():
    app = create_app(Settings(database_url=None, jwt_secret=SECRET))
    operations = _openapi_operations(app)

    implemented = {op for op in operations if op[1].startswith(("/api/v1/", "/internal/v1/"))}
    assert implemented == IMPLEMENTED
    assert ACTUATOR <= operations


def test_every_java_mapping_is_implemented_or_in_the_backlog():
    java = _java_endpoints()
    backlog = _backlog()

    assert IMPLEMENTED <= java
    assert backlog <= java
    assert IMPLEMENTED.isdisjoint(backlog)
    assert IMPLEMENTED | backlog == java

    remaining = len(java) - len(IMPLEMENTED)
    assert remaining == len(backlog)
    print(
        "contract coverage: %d/%d implemented, %d remaining "
        "(api_v1=%d, internal_v1=%d)"
        % (
            len(IMPLEMENTED),
            len(java),
            remaining,
            sum(1 for _, path in backlog if path.startswith("/api/v1/")),
            sum(1 for _, path in backlog if path.startswith("/internal/v1/")),
        )
    )