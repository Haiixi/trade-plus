from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from conftest import (
    seed_strategy,
    seed_strategy_subscription,
    seed_strategy_version,
)
from fastapi.testclient import TestClient

UTC = timezone.utc
STRATEGY_A = UUID("11111111-1111-4111-8111-111111111111")
STRATEGY_B = UUID("22222222-2222-4222-8222-222222222222")
STRATEGY_OTHER = UUID("33333333-3333-4333-8333-333333333333")
ACCOUNT = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
CONNECTION = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")


def _auth(client: TestClient, email: str = "strategy@tradepulse.test") -> dict[str, str]:
    tokens = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "secret1"}
    ).json()
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def test_strategy_list_returns_own_strategies_with_latest_version_summary(
    client: TestClient, store
):
    headers = _auth(client)
    user_id = next(iter(store.users))
    seed_strategy(
        store,
        user_id=user_id,
        public_id=STRATEGY_A,
        name="Alpha",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 2, tzinfo=UTC),
    )
    seed_strategy(
        store,
        user_id=user_id,
        public_id=STRATEGY_B,
        name="Beta",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 3, tzinfo=UTC),
        status="PAUSED",
        error_count=2,
        last_error="boom",
    )
    seed_strategy(
        store,
        user_id=user_id + 1,
        public_id=STRATEGY_OTHER,
        name="Hidden",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 4, tzinfo=UTC),
    )
    for strategy, version_no in ((store.strategies[0], 1), (store.strategies[1], 1)):
        seed_strategy_version(
            store,
            strategy=strategy,
            version_no=version_no,
            created_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
    seed_strategy_version(
        store,
        strategy=store.strategies[0],
        version_no=2,
        created_at=datetime(2024, 1, 2, tzinfo=UTC),
        transpile_status="FAILED",
        transpile_error="syntax",
    )

    response = client.get("/api/v1/strategies", headers=headers)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["name"] for item in items] == ["Beta", "Alpha"]

    beta, alpha = items
    assert beta["publicId"] == str(STRATEGY_B)
    assert beta["status"] == "PAUSED"
    assert beta["errorCount"] == 2
    assert beta["lastError"] == "boom"
    assert beta["latestVersion"] == {
        "versionNo": 1,
        "dialect": "PYTHON",
        "transpileStatus": "OK",
        "transpileError": None,
        "createdAt": "2024-01-01T00:00:00Z",
    }
    assert "sourceText" not in beta["latestVersion"]
    assert alpha["latestVersion"]["versionNo"] == 2
    assert alpha["latestVersion"]["transpileStatus"] == "FAILED"
    assert alpha["latestVersion"]["transpileError"] == "syntax"


def test_strategy_detail_includes_source_execution_and_subscriptions(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    strategy = seed_strategy(
        store,
        user_id=user_id,
        public_id=STRATEGY_A,
        name="Alpha",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 2, tzinfo=UTC),
        execution_json={
            "mode": "paper",
            "accountPublicId": str(ACCOUNT),
            "qty": 2,
            "connectionPublicId": str(CONNECTION),
        },
    )
    seed_strategy_version(
        store,
        strategy=strategy,
        version_no=1,
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        source_text="print('v1')",
    )
    seed_strategy_version(
        store,
        strategy=strategy,
        version_no=2,
        created_at=datetime(2024, 1, 2, tzinfo=UTC),
        source_text="print('v2')",
        executable_source="print('compiled')",
    )
    seed_strategy_subscription(
        store,
        strategy=strategy,
        public_id=UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc"),
        created_at=datetime(2024, 1, 2, tzinfo=UTC),
        execution_json={"mode": "off"},
    )

    response = client.get(f"/api/v1/strategies/{STRATEGY_A}", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["latestVersion"] == {
        "versionNo": 2,
        "dialect": "PYTHON",
        "sourceText": "print('v2')",
        "executableSource": "print('compiled')",
        "transpileStatus": "OK",
        "transpileError": None,
        "createdAt": "2024-01-02T00:00:00Z",
    }
    assert body["execution"] == {
        "mode": "PAPER",
        "accountPublicId": str(ACCOUNT),
        "qty": "2",
        "connectionPublicId": str(CONNECTION),
    }
    assert body["subscriptions"] == [
        {
            "publicId": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
            "instrumentId": "CRYPTO:ETHUSDT",
            "interval": "4h",
            "status": "PAUSED",
            "execution": {
                "mode": "OFF",
                "accountPublicId": None,
                "qty": None,
                "connectionPublicId": None,
            },
        }
    ]


def test_strategy_detail_rejects_foreign_malformed_and_missing_ids(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    strategy = seed_strategy(
        store,
        user_id=user_id + 1,
        public_id=STRATEGY_OTHER,
        name="Hidden",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 1, tzinfo=UTC),
    )
    seed_strategy_version(
        store, strategy=strategy, version_no=1, created_at=datetime(2024, 1, 1, tzinfo=UTC)
    )

    foreign = client.get(f"/api/v1/strategies/{STRATEGY_OTHER}", headers=headers)
    assert foreign.status_code == 403
    assert foreign.json() == {"code": "FORBIDDEN", "message": "Strategy access denied"}

    malformed = client.get("/api/v1/strategies/not-a-uuid", headers=headers)
    assert malformed.status_code == 404
    assert malformed.json() == {"code": "NOT_FOUND", "message": "Strategy not found"}

    missing = client.get(f"/api/v1/strategies/{UUID(int=0)}", headers=headers)
    assert missing.status_code == 404

def test_strategy_ids_follow_spring_uuid_conversion(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    short = UUID("00000001-0001-0001-0001-000000000001")
    strategy = seed_strategy(
        store,
        user_id=user_id,
        public_id=short,
        name="Short",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 1, tzinfo=UTC),
    )
    seed_strategy_version(
        store, strategy=strategy, version_no=1, created_at=datetime(2024, 1, 1, tzinfo=UTC)
    )

    for raw in (
        str(short),
        "1-1-1-1-1",
        "00000001-0001-0001-0001-00000000001",
    ):
        response = client.get(f"/api/v1/strategies/{raw}", headers=headers)
        assert response.status_code == 200, raw

    for raw in (
        "00000001000100010001000000000001",
        "{" + str(short) + "}",
        "%20" + str(short) + "%20",
        "not-a-uuid",
    ):
        response = client.get(f"/api/v1/strategies/{raw}", headers=headers)
        assert response.status_code == 404, raw
