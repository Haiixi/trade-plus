from __future__ import annotations

import asyncio
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import TEST_JWT_SECRET, MemoryAuthStore, MemoryStoreFactory
from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.main import create_app


def _settings(**overrides) -> Settings:
    values = {"database_url": "postgresql://test/test", "jwt_secret": TEST_JWT_SECRET, "bcrypt_rounds": 4}
    values.update(overrides)
    return Settings(**values)


def test_commit_happens_before_success_response():
    store = MemoryAuthStore()
    factory = MemoryStoreFactory(store)
    app = create_app(_settings(), factory)
    events: list[str] = []
    factory.events = events

    class Recorder:
        async def __call__(self, scope, receive, send):
            async def capture(message):
                events.append(message["type"])
                await send(message)

            await app(scope, receive, capture)

    async def request():
        transport = httpx.ASGITransport(app=Recorder())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/v1/auth/register",
                json={"email": "commit@tradepulse.test", "password": "secret1"},
            )

    response = asyncio.run(request())
    assert response.status_code == 201
    assert "commit" in events
    assert events.index("commit") < events.index("http.response.start")


def test_commit_failure_returns_only_a_failure_response_and_rolls_back():
    store = MemoryAuthStore()
    factory = MemoryStoreFactory(store)
    factory.commit_error = RuntimeError("commit failed")
    app = create_app(_settings(), factory)
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post(
        "/api/v1/auth/register",
        json={"email": "rollback@tradepulse.test", "password": "secret1"},
    )
    assert response.status_code == 500
    assert "accessToken" not in response.text
    assert store.users == {}


def test_startup_schema_check_refuses_unmigrated_database():
    store = MemoryAuthStore()
    store.schema_ready_flag = False
    app = create_app(_settings(startup_schema_check=True), MemoryStoreFactory(store))

    with pytest.raises(RuntimeError, match="V28"):
        with TestClient(app):
            pass


def test_startup_schema_check_passes_after_migrations():
    store = MemoryAuthStore()
    app = create_app(_settings(startup_schema_check=True), MemoryStoreFactory(store))

    with TestClient(app) as client:
        assert client.get("/actuator/health").status_code == 200


def test_slow_login_does_not_block_health_on_the_same_event_loop():
    class BlockingStore(MemoryAuthStore):
        def __init__(self):
            super().__init__()
            self.entered = threading.Event()
            self.released = threading.Event()

        def find_user_by_email(self, email):
            self.entered.set()
            assert self.released.wait(10), "test did not release the login"
            return super().find_user_by_email(email)

    store = BlockingStore()
    app = create_app(_settings(), MemoryStoreFactory(store))

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            login_task = asyncio.create_task(
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "nobody@tradepulse.test", "password": "secret1"},
                )
            )
            # Deterministic interleaving: health is issued only after the login
            # handler is provably parked inside the authentication lookup.
            assert await asyncio.to_thread(store.entered.wait, 5)
            assert not login_task.done()
            started = time.perf_counter()
            health = await client.get("/actuator/health")
            elapsed = time.perf_counter() - started
            assert not login_task.done(), "health must return while login is still pending"
            store.released.set()
            login = await login_task
            return login, health, elapsed

    login, health, elapsed = asyncio.run(scenario())
    assert login.status_code == 401
    assert health.status_code == 200
    assert elapsed < 1.0, f"health blocked for {elapsed:.2f}s behind a slow login"