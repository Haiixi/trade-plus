"""FastAPI endpoint-level tests for /v1/indicators/* (TestClient, no server)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tradepulse_runtime import main as runtime_main
from tradepulse_runtime.main import app

client = TestClient(app)

RANGE_SOURCE = '''
META = {
    "overlay": False,
    "params": [{"key": "n", "type": "int", "default": 3, "min": 1, "max": 10}],
    "series": [{"key": "v", "type": "line"}],
}

def compute(ctx):
    n = ctx["params"]["n"]
    assert isinstance(n, int), f"param n must stay int, got {type(n)}"
    bars = ctx["bars"]
    return [
        {"openTime": b["openTime"], "values": {"v": float(len(bars) % n)}}
        for b in bars[-n:]
    ]
'''


def _bars(count: int) -> list[dict[str, str]]:
    return [
        {
            "openTime": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}Z",
            "open": "1",
            "high": "2",
            "low": "0.5",
            "close": str(1 + i),
            "volume": "10",
        }
        for i in range(count)
    ]


def test_validate_endpoint_ok() -> None:
    res = client.post("/v1/indicators/validate", json={"sourceText": RANGE_SOURCE})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "OK"
    assert body["meta"]["params"][0]["default"] == 3


def test_validate_endpoint_rejects_dunder_escape() -> None:
    source = (
        "META = {'series': [{'key': 'a'}]}\n"
        "def compute(ctx):\n"
        "    x = ().__class__.__base__\n"
        "    return []\n"
    )
    res = client.post("/v1/indicators/validate", json={"sourceText": source})
    assert res.status_code == 200
    assert res.json()["status"] == "FAILED"
    assert "dunder" in res.json()["error"]


def test_compute_endpoint_preserves_int_params() -> None:
    """P0 回归：pydantic 曾把 int 参数强转 float，导致 range()/索引类代码必败。"""
    res = client.post(
        "/v1/indicators/compute",
        json={
            "sourceText": RANGE_SOURCE,
            "bars": _bars(20),
            "params": {"n": 3},  # Java 端 int 参数序列化为 JSON int
            "seriesKeys": ["v"],
            "limit": 5,
        },
    )
    assert res.status_code == 200, res.text
    points = res.json()["points"]
    assert len(points) == 3  # min(limit=5, n=3 个输出)


def test_compute_endpoint_rejects_out_of_range_timeout() -> None:
    res = client.post(
        "/v1/indicators/compute",
        json={
            "sourceText": RANGE_SOURCE,
            "bars": _bars(3),
            "params": {},
            "seriesKeys": ["v"],
            "timeout": 999999,
        },
    )
    assert res.status_code == 422  # pydantic le=10 拒绝


def test_compute_endpoint_rejects_oversized_bar_fields() -> None:
    bars = _bars(1)
    bars[0]["open"] = "9" * 100  # 超过 max_length=64
    res = client.post(
        "/v1/indicators/compute",
        json={
            "sourceText": RANGE_SOURCE,
            "bars": bars,
            "params": {},
            "seriesKeys": ["v"],
        },
    )
    assert res.status_code == 422


def test_runtime_token_enforced_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_main, "_RUNTIME_TOKEN", "secret-token")
    no_header = client.post("/v1/indicators/validate", json={"sourceText": RANGE_SOURCE})
    assert no_header.status_code == 403

    wrong = client.post(
        "/v1/indicators/validate",
        json={"sourceText": RANGE_SOURCE},
        headers={"X-Runtime-Token": "wrong"},
    )
    assert wrong.status_code == 403

    ok = client.post(
        "/v1/indicators/validate",
        json={"sourceText": RANGE_SOURCE},
        headers={"X-Runtime-Token": "secret-token"},
    )
    assert ok.status_code == 200


def test_runtime_token_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_main, "_RUNTIME_TOKEN", "")
    res = client.post("/v1/indicators/validate", json={"sourceText": RANGE_SOURCE})
    assert res.status_code == 200
