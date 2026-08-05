from fastapi.testclient import TestClient
from tradepulse_runtime.main import app

client = TestClient(app)


def test_health_returns_contract_version():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UP"
    assert body["contractVersion"] == "1"
