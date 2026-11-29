from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from conftest import seed_custom_indicator
from fastapi.testclient import TestClient

UTC = timezone.utc
INDICATOR_A = UUID("11111111-1111-4111-8111-111111111111")
INDICATOR_B = UUID("22222222-2222-4222-8222-222222222222")
FOREIGN = UUID("33333333-3333-4333-8333-333333333333")


def _auth(client: TestClient, email: str = "indicator@tradepulse.test") -> dict[str, str]:
    tokens = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "secret1"}
    ).json()
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def test_custom_indicator_list_and_detail_match_java_response(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    seed_custom_indicator(
        store,
        user_id=user_id,
        public_id=INDICATOR_A,
        name="Alpha",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 2, tzinfo=UTC),
        description="first",
        overlay=True,
        warmup=50,
        params=[{"key": "fast", "type": "int", "default": 9}],
        series=[{"key": "line", "type": "line", "color": "#fff"}],
        source_text="def compute(ctx):\n    return {}\n",
    )
    seed_custom_indicator(
        store,
        user_id=user_id,
        public_id=INDICATOR_B,
        name="Beta",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 3, tzinfo=UTC),
        status="ERROR",
        last_error="boom",
    )
    seed_custom_indicator(
        store,
        user_id=user_id + 1,
        public_id=FOREIGN,
        name="Hidden",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 4, tzinfo=UTC),
    )

    listed = client.get("/api/v1/custom-indicators", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [item["name"] for item in listed.json()] == ["Beta", "Alpha"]
    beta = listed.json()[0]
    assert beta["status"] == "ERROR"
    assert beta["lastError"] == "boom"

    detail = client.get(f"/api/v1/custom-indicators/{INDICATOR_A}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "publicId": str(INDICATOR_A),
        "name": "Alpha",
        "description": "first",
        "overlay": True,
        "warmup": 50,
        "params": [{"key": "fast", "type": "int", "default": 9}],
        "series": [{"key": "line", "type": "line", "color": "#fff"}],
        "status": "ACTIVE",
        "lastError": None,
        "sourceText": "def compute(ctx):\n    return {}\n",
        "createdAt": "2024-01-01T00:00:00Z",
        "updatedAt": "2024-01-02T00:00:00Z",
    }


def test_custom_indicator_detail_rejects_foreign_and_malformed_ids(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    seed_custom_indicator(
        store,
        user_id=user_id + 1,
        public_id=FOREIGN,
        name="Hidden",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 1, tzinfo=UTC),
    )

    foreign = client.get(f"/api/v1/custom-indicators/{FOREIGN}", headers=headers)
    assert foreign.status_code == 404
    assert foreign.json() == {"code": "NOT_FOUND", "message": "Indicator not found"}

    malformed = client.get("/api/v1/custom-indicators/not-a-uuid", headers=headers)
    assert malformed.status_code == 400
    assert malformed.json()["status"] == 400

    shortened = client.get("/api/v1/custom-indicators/1-1-1-1-1", headers=headers)
    assert shortened.status_code == 404
    assert shortened.json()["message"] == "Indicator not found"

def test_indicator_path_uuid_binding_trims_whitespace_but_rejects_braces_and_long(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    seed_custom_indicator(
        store,
        user_id=user_id,
        public_id=INDICATOR_A,
        name="Alpha",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 1, tzinfo=UTC),
    )

    for raw in (f"  {INDICATOR_A}  ", str(INDICATOR_A).replace("-", " - ")):
        response = client.get(f"/api/v1/custom-indicators/{raw}", headers=headers)
        assert response.status_code == 200, raw

    for raw in (
        "{" + str(INDICATOR_A) + "}",
        str(INDICATOR_A) + "0",
        str(INDICATOR_A).replace("-", ""),
    ):
        response = client.get(f"/api/v1/custom-indicators/{raw}", headers=headers)
        assert response.status_code == 400, raw
