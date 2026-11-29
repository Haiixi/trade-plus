"""Round 20 R4 regression: default error body timestamp shape (F1b).

Java's BasicErrorController renders ``timestamp`` from a ``java.util.Date``
(DefaultErrorAttributes in spring-boot-webmvc-4.1.0) through Jackson's
``StdDateFormat``: always exactly 3 millisecond digits and a ``Z`` suffix,
e.g. ``2026-11-27T09:46:32.864Z``. The Python public API produced
``...+00:00`` instead, which the R4 two-backend comparison initially masked
by normalizing both to ``<ts>``. These tests pin the Java-compatible shape.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from tradepulse_runtime.public_api.errors import default_error_body

JAVA_TIMESTAMP_SHAPE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"
)


def test_default_error_body_timestamp_matches_java_shape():
    body = default_error_body(400, "Bad Request", "/api/v1/marketdata/instruments")
    assert body["status"] == 400
    assert body["error"] == "Bad Request"
    assert body["path"] == "/api/v1/marketdata/instruments"
    assert JAVA_TIMESTAMP_SHAPE.match(body["timestamp"]), body["timestamp"]
    assert not body["timestamp"].endswith("+00:00")


def test_missing_asset_class_returns_java_shaped_default_error(
    client: TestClient, store
) -> None:
    tokens = client.post(
        "/api/v1/auth/register",
        json={"email": "ts-shape@tradepulse.test", "password": "secret1"},
    ).json()
    response = client.get(
        "/api/v1/marketdata/instruments",
        headers={"Authorization": f"Bearer {tokens['accessToken']}"},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["status"] == 400
    assert body["error"] == "Bad Request"
    assert body["path"] == "/api/v1/marketdata/instruments"
    assert JAVA_TIMESTAMP_SHAPE.match(body["timestamp"]), body["timestamp"]
