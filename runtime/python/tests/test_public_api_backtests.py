from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from conftest import seed_backtest_job, seed_strategy
from fastapi.testclient import TestClient

UTC = timezone.utc
JOB_A = UUID("11111111-1111-4111-8111-111111111111")
JOB_B = UUID("22222222-2222-4222-8222-222222222222")
FOREIGN = UUID("33333333-3333-4333-8333-333333333333")
STRATEGY = UUID("44444444-4444-4444-8444-444444444444")


def _auth(client: TestClient) -> dict[str, str]:
    tokens = client.post(
        "/api/v1/auth/register", json={"email": "bt@tradepulse.test", "password": "secret1"}
    ).json()
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def test_backtest_list_and_detail_match_java_shape(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    seed_strategy(
        store,
        user_id=user_id,
        public_id=STRATEGY,
        name="S",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 1, tzinfo=UTC),
    )
    seed_backtest_job(
        store,
        user_id=user_id,
        public_id=JOB_A,
        strategy_public_id=STRATEGY,
        created_at=datetime(2024, 1, 2, tzinfo=UTC),
        updated_at=datetime(2024, 1, 2, tzinfo=UTC),
        initial_cash=Decimal("10000.00"),
    )
    seed_backtest_job(
        store,
        user_id=user_id,
        public_id=JOB_B,
        created_at=datetime(2024, 1, 3, tzinfo=UTC),
        updated_at=datetime(2024, 1, 3, tzinfo=UTC),
        status="CANCELLED",
        instrument_id="CRYPTO:ETHUSDT",
        error_message="cancelled",
    )
    seed_backtest_job(
        store,
        user_id=user_id + 1,
        public_id=FOREIGN,
        created_at=datetime(2024, 1, 4, tzinfo=UTC),
        updated_at=datetime(2024, 1, 4, tzinfo=UTC),
    )

    listed = client.get("/api/v1/backtests", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [item["publicId"] for item in listed.json()["items"]] == [str(JOB_B), str(JOB_A)]
    assert listed.json()["items"][0]["status"] == "CANCELLED"

    filtered = client.get(
        "/api/v1/backtests", params={"status": " succeeded "}, headers=headers
    ).json()
    assert [item["publicId"] for item in filtered["items"]] == [str(JOB_A)]

    detail = client.get(f"/api/v1/backtests/{JOB_A}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "publicId": str(JOB_A),
        "strategyPublicId": str(STRATEGY),
        "instrumentId": "CRYPTO:BTCUSDT",
        "interval": "1h",
        "startTime": "2024-01-01T00:00:00Z",
        "endTime": "2024-02-01T00:00:00Z",
        "initialCash": "10000",
        "allowGaps": False,
        "followLive": False,
        "status": "SUCCEEDED",
        "paramsHash": "hash",
        "dataAsOf": "2024-02-01T00:00:00Z",
        "barCount": 744,
        "errorMessage": None,
        "createdAt": "2024-01-02T00:00:00Z",
        "updatedAt": "2024-01-02T00:00:00Z",
    }


def test_backtest_detail_rejects_invalid_and_foreign_ids(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    seed_backtest_job(
        store,
        user_id=user_id + 1,
        public_id=FOREIGN,
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 1, tzinfo=UTC),
    )

    foreign = client.get(f"/api/v1/backtests/{FOREIGN}", headers=headers)
    assert foreign.status_code == 404
    assert foreign.json() == {"code": "NOT_FOUND", "message": "Backtest job not found"}

    invalid = client.get("/api/v1/backtests/not-a-uuid", headers=headers)
    assert invalid.status_code == 400
    assert invalid.json() == {"code": "VALIDATION_ERROR", "message": "publicId must be a UUID"}

    trimmed = client.get(f"/api/v1/backtests/%20{FOREIGN}%20", headers=headers)
    assert trimmed.status_code == 404
