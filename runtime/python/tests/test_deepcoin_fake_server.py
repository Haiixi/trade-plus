"""本地假 Deepcoin 服务：鉴权校验、脚本化行为、成交/撤单控制、requests_seen 脱敏。"""

from __future__ import annotations

import json
import time
from decimal import Decimal

import httpx
import pytest

from support import load_fake_deepcoin
from tradepulse_runtime.execution_engine import deepcoin
from tradepulse_runtime.execution_engine.deepcoin import (
    Accepted,
    DeepcoinClient,
    DeepcoinCredentials,
    ReadResult,
    Rejected,
    Unknown,
)

fake_mod = load_fake_deepcoin()
FakeDeepcoinServer = fake_mod.FakeDeepcoinServer

CREDS = DeepcoinCredentials("r20-test-key", "r20-test-secret-key", "r20-test-passphrase")


@pytest.fixture(autouse=True)
def _fast_throttle(monkeypatch):
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    deepcoin.reset_throttle()
    yield
    deepcoin.reset_throttle()


@pytest.fixture()
def server():
    srv = FakeDeepcoinServer().start()
    try:
        yield srv
    finally:
        srv.shutdown()


def _signed_headers(method, request_path, body, **overrides):
    ts = "2026-12-20T12:00:00.123Z"
    headers = {
        "DC-ACCESS-KEY": "r20-test-key",
        "DC-ACCESS-PASSPHRASE": "r20-test-passphrase",
        "DC-ACCESS-TIMESTAMP": ts,
        "DC-ACCESS-SIGN": deepcoin.sign(
            "r20-test-secret-key", ts, method, request_path, body
        ),
    }
    if method == "POST":
        headers["Content-Type"] = "application/json"
    for key, value in overrides.items():
        if value is None:
            headers.pop(key, None)
        else:
            headers[key] = value
    return headers


def _request(server, method, path, *, params=None, payload=None, headers=None):
    query = deepcoin.canonical_query(params) if params else ""
    request_path = f"{path}?{query}" if query else path
    body = (
        json.dumps(payload, separators=(",", ":"), sort_keys=True)
        if payload is not None
        else ""
    )
    hdrs = headers
    if hdrs is None:
        hdrs = _signed_headers(method, request_path, body)
    with httpx.Client(timeout=2.0) as client:
        return client.request(
            method,
            server.base_url + request_path,
            headers=hdrs,
            content=body.encode("utf-8") if method != "GET" else None,
        )


def test_private_endpoint_requires_all_four_headers_and_credentials(server):
    path = "/deepcoin/account/uid"
    cases = [
        ({"DC-ACCESS-KEY": None}, "50103", 401),
        ({"DC-ACCESS-PASSPHRASE": None}, "50104", 401),
        ({"DC-ACCESS-SIGN": None}, "50106", 401),
        ({"DC-ACCESS-TIMESTAMP": None}, "50107", 401),
        ({"DC-ACCESS-KEY": "wrong-key"}, "50113", 401),
        ({"DC-ACCESS-PASSPHRASE": "wrong-passphrase"}, "50105", 401),
        ({"DC-ACCESS-TIMESTAMP": "2026-12-20 12:00:00"}, "50112", 401),
        ({"DC-ACCESS-SIGN": "AAAA"}, "50111", 401),
    ]
    for overrides, code, status in cases:
        headers = _signed_headers("GET", path, "", **overrides)
        response = _request(server, "GET", path, headers=headers)
        assert response.status_code == status, overrides
        body = response.json()
        assert str(body["code"]) == code, overrides

    ok = _request(server, "GET", path)
    assert ok.status_code == 200
    assert ok.json()["code"] == "0"
    assert ok.json()["data"]["uid"] == "r20-test-uid"


def test_signature_is_recomputed_over_actual_path_and_raw_body(server):
    path = "/deepcoin/trade/order"
    payload = {
        "instId": "BTC-USDT-SWAP",
        "tdMode": "cross",
        "side": "buy",
        "posSide": "long",
        "mrgPosition": "merge",
        "ordType": "market",
        "sz": "3",
        "clOrdId": "TP000000001000000001",
    }
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    headers = _signed_headers("POST", path, body)
    # 篡改实际发送的 body，签名不再匹配 -> 50111
    tampered = body.replace('"sz":"3"', '"sz":"4"')
    response = _request(server, "POST", path, payload=payload, headers=headers)
    # first request used matching body and should succeed
    assert response.status_code == 200
    assert response.json()["data"]["sCode"] == "0"

    payload2 = dict(payload, clOrdId="TP000000001000000002")
    body2 = json.dumps(payload2, separators=(",", ":"), sort_keys=True)
    headers2 = _signed_headers("POST", path, body2)
    with httpx.Client(timeout=2.0) as client:
        bad = client.post(
            server.base_url + path,
            headers=headers2,
            content=tampered.encode("utf-8"),
        )
    assert bad.status_code == 401
    assert bad.json()["code"] == "50111"


def test_public_instruments_endpoint_does_not_require_signature(server):
    with httpx.Client(timeout=2.0) as client:
        response = client.get(
            server.base_url
            + "/deepcoin/market/instruments?instId=BTC-USDT-SWAP&instType=SWAP"
        )
    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 1
    assert data[0]["ctVal"] == "0.001"
    assert data[0]["lotSz"] == "1"
    assert data[0]["minSz"] == "1"
    assert data[0]["tickSz"] == "0.1"
    assert data[0]["maxMktSz"] == "200000"

    # 方法/路径仍校验：POST 公开路径返回 405/50115（不验签）
    with httpx.Client(timeout=2.0) as client:
        bad_method = client.post(server.base_url + "/deepcoin/market/instruments")
    assert bad_method.status_code == 405
    assert bad_method.json()["code"] == "50115"
    with httpx.Client(timeout=2.0) as client:
        bad_path = client.get(server.base_url + "/deepcoin/unknown")
    assert bad_path.status_code == 404


def test_requests_seen_records_only_method_path_sanitized_body(server):
    _request(server, "GET", "/deepcoin/account/uid")
    payload = {
        "instId": "BTC-USDT-SWAP",
        "tdMode": "cross",
        "side": "buy",
        "posSide": "long",
        "mrgPosition": "merge",
        "ordType": "market",
        "sz": "1",
        "clOrdId": "TP000000001000000003",
    }
    _request(server, "POST", "/deepcoin/trade/order", payload=payload)
    assert len(server.requests_seen) == 2
    for entry in server.requests_seen:
        assert set(entry) == {"method", "path", "body"}
        assert "DC-ACCESS" not in repr(entry)
        assert "r20-test-key" not in repr(entry)
        assert "r20-test-passphrase" not in repr(entry)
        assert "r20-test-secret-key" not in repr(entry)
    assert server.requests_seen[0] == {
        "method": "GET",
        "path": "/deepcoin/account/uid",
        "body": None,
    }
    assert server.requests_seen[1]["method"] == "POST"
    assert server.requests_seen[1]["path"] == "/deepcoin/trade/order"
    assert server.requests_seen[1]["body"]["clOrdId"] == "TP000000001000000003"


def test_sanitize_body_redacts_sensitive_keys():
    sanitized = fake_mod._sanitize(
        {
            "clOrdId": "TP000000001000000001",
            "apiKey": "secret-key",
            "nested": {"passphrase": "p", "signature": "s", "ok": 1},
            "list": [{"secret": "x"}],
        }
    )
    assert sanitized == {
        "clOrdId": "TP000000001000000001",
        "apiKey": "***",
        "nested": {"passphrase": "***", "signature": "***", "ok": 1},
        "list": [{"secret": "***"}],
    }


def test_duplicate_client_order_id_returns_s_code_52001(server):
    client = DeepcoinClient(
        httpx.Client(timeout=2.0), base_url=server.base_url, creds=CREDS
    )
    payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=1,
        cl_ord_id="TP000000001000000004",
    )
    first = client.place_order(payload)
    assert isinstance(first, Accepted)
    second = client.place_order(payload)
    assert isinstance(second, Rejected)
    assert second.code == "52001"
    assert second.msg == "duplicate clOrdId"
    assert len(server.orders) == 1


def test_scripted_behaviors_reject_http500_disconnect_timeout(server):
    base_payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=3,
        cl_ord_id="TP000000001000000010",
    )
    server.set_order_behavior("reject", "TP000000001000000010")
    client = DeepcoinClient(
        httpx.Client(timeout=1.0), base_url=server.base_url, creds=CREDS
    )
    rejected = client.place_order(base_payload)
    assert isinstance(rejected, Rejected)
    assert rejected.code == "51008"
    assert rejected.msg == "Insufficient balance"
    assert len(server.orders) == 0

    server.set_order_behavior("http500", "TP000000001000000011")
    five_hundred = client.place_order(dict(base_payload, clOrdId="TP000000001000000011"))
    assert isinstance(five_hundred, Unknown)

    server.set_order_behavior("disconnect", "TP000000001000000012")
    disconnected = client.place_order(
        dict(base_payload, clOrdId="TP000000001000000012")
    )
    assert isinstance(disconnected, Unknown)
    # disconnect 为请求处理前断连：服务端不建单，无法靠查询恢复
    assert not any(
        o["clOrdId"] == "TP000000001000000012" for o in server.orders.values()
    )

    server.set_order_behavior("timeout", "TP000000001000000013")
    server.timeout_hold_sec = 0.25
    short_client = DeepcoinClient(
        httpx.Client(timeout=0.05), base_url=server.base_url, creds=CREDS
    )
    timed_out = short_client.place_order(
        dict(base_payload, clOrdId="TP000000001000000013")
    )
    assert isinstance(timed_out, Unknown)
    assert timed_out.reason == "TIMEOUT"


def test_accept_then_partial_and_fill_behavior(server):
    client = DeepcoinClient(
        httpx.Client(timeout=1.0), base_url=server.base_url, creds=CREDS
    )
    partial_payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=3,
        cl_ord_id="TP000000001000000020",
    )
    server.set_order_behavior("accept_then_partial", "TP000000001000000020")
    accepted = client.place_order(partial_payload)
    assert isinstance(accepted, Accepted)
    queried = client.get_order("BTC-USDT-SWAP", accepted.venue_order_id)
    assert isinstance(queried, ReadResult)
    assert queried.data[0]["state"] == "partially_filled"
    assert queried.data[0]["accFillSz"] == "1"

    fill_payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:ETH-USDT",
        direction="SHORT",
        position_effect="OPEN",
        order_type="LIMIT",
        contracts=2,
        cl_ord_id="TP000000001000000021",
        limit_price="3000.5",
    )
    server.set_order_behavior("accept_then_fill", "TP000000001000000021")
    accepted2 = client.place_order(fill_payload)
    assert isinstance(accepted2, Accepted)
    queried2 = client.get_order("ETH-USDT-SWAP", accepted2.venue_order_id)
    assert queried2.data[0]["state"] == "filled"
    assert queried2.data[0]["accFillSz"] == "2"


def test_fill_order_partial_then_full_and_fills_list(server):
    client = DeepcoinClient(
        httpx.Client(timeout=1.0), base_url=server.base_url, creds=CREDS
    )
    payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=3,
        cl_ord_id="TP000000001000000030",
    )
    accepted = client.place_order(payload)
    assert isinstance(accepted, Accepted)
    cl_ord_id = "TP000000001000000030"

    pending = client.list_pending("BTC-USDT-SWAP")
    assert isinstance(pending, ReadResult)
    assert [row["clOrdId"] for row in pending.data] == [cl_ord_id]

    fill1 = server.fill_order(cl_ord_id, 1, "100000", "0.03")
    assert fill1["fillSz"] == "1"
    pending = client.list_pending("BTC-USDT-SWAP")
    assert pending.data[0]["state"] == "partially_filled"
    assert pending.data[0]["accFillSz"] == "1"

    fill2 = server.fill_order(cl_ord_id, 2, "110000", "0.066")
    assert fill2["fillSz"] == "2"
    assert client.list_pending("BTC-USDT-SWAP").data == []
    order = client.get_order("BTC-USDT-SWAP", accepted.venue_order_id)
    assert order.data[0]["state"] == "filled"
    assert order.data[0]["accFillSz"] == "3"
    fills = client.list_fills("BTC-USDT-SWAP", ord_id=accepted.venue_order_id)
    assert isinstance(fills, ReadResult)
    assert len(fills.data) == 2
    assert [row["tradeId"] for row in fills.data] == ["1", "2"]
    assert all(row["clOrdId"] == cl_ord_id for row in fills.data)
    history = client.list_history("BTC-USDT-SWAP")
    assert isinstance(history, ReadResult)
    assert history.data[0]["state"] == "filled"


def test_cancel_endpoint_and_control_methods(server):
    client = DeepcoinClient(
        httpx.Client(timeout=1.0), base_url=server.base_url, creds=CREDS
    )
    payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=1,
        cl_ord_id="TP000000001000000040",
    )
    accepted = client.place_order(payload)
    assert isinstance(accepted, Accepted)
    cancelled = client.cancel_order("BTC-USDT-SWAP", accepted.venue_order_id)
    assert isinstance(cancelled, Accepted)
    order = client.get_order("BTC-USDT-SWAP", accepted.venue_order_id)
    assert order.data[0]["state"] == "canceled"
    history = client.list_history("BTC-USDT-SWAP")
    assert history.data[0]["state"] == "canceled"
    again = client.cancel_order("BTC-USDT-SWAP", accepted.venue_order_id)
    assert isinstance(again, Rejected)
    assert again.code == "51400"

    # 控制方法 cancel_order（直接改状态）
    payload2 = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=1,
        cl_ord_id="TP000000001000000041",
    )
    accepted2 = client.place_order(payload2)
    assert isinstance(accepted2, Accepted)
    public = server.cancel_order(accepted2.venue_order_id)
    assert public is not None and public["state"] == "canceled"

    # 撤单 reject 行为
    payload3 = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=1,
        cl_ord_id="TP000000001000000042",
    )
    accepted3 = client.place_order(payload3)
    assert isinstance(accepted3, Accepted)
    server.set_cancel_behavior("reject", accepted3.venue_order_id)
    rejected = client.cancel_order("BTC-USDT-SWAP", accepted3.venue_order_id)
    assert isinstance(rejected, Rejected)
    assert rejected.code == "51400"
    order3 = client.get_order("BTC-USDT-SWAP", accepted3.venue_order_id)
    assert order3.data[0]["state"] == "live"

    # 撤单 timeout 行为：服务端不撤单且无响应 -> Unknown
    payload4 = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=1,
        cl_ord_id="TP000000001000000043",
    )
    accepted4 = client.place_order(payload4)
    assert isinstance(accepted4, Accepted)
    server.set_cancel_behavior("timeout", accepted4.venue_order_id)
    server.timeout_hold_sec = 0.25
    short_client = DeepcoinClient(
        httpx.Client(timeout=0.05), base_url=server.base_url, creds=CREDS
    )
    timed_out = short_client.cancel_order("BTC-USDT-SWAP", accepted4.venue_order_id)
    assert isinstance(timed_out, Unknown)
    assert timed_out.reason == "TIMEOUT"


def test_account_endpoints_return_configured_state(server):
    server.set_positions(
        [
            {
                "instType": "SWAP",
                "mgnMode": "cross",
                "instId": "BTC-USDT-SWAP",
                "posId": "p1",
                "posSide": "long",
                "pos": "3",
                "avgPx": "100000",
                "lever": "5",
                "liqPx": "",
                "useMargin": "60",
                "mrgPosition": "merge",
                "ccy": "USDT",
                "uTime": "1",
                "cTime": "1",
            }
        ]
    )
    server.set_leverage("BTC-USDT-SWAP", 7)
    balances = _request(
        server, "GET", "/deepcoin/account/balances", params={"instType": "SWAP"}
    )
    assert balances.status_code == 200
    assert balances.json()["data"][0]["ccy"] == "USDT"
    positions = _request(
        server, "GET", "/deepcoin/account/positions", params={"instType": "SWAP"}
    )
    assert positions.json()["data"][0]["pos"] == "3"
    leverage = _request(
        server,
        "GET",
        "/deepcoin/account/leverage-info",
        params={"instId": "BTC-USDT-SWAP", "mgnMode": "cross", "mrgPosition": "merge"},
    )
    assert leverage.json()["data"]["lever"] == "7"


# ---------------------------------------------------------------------------
# 第 28 轮：触发单支持
# ---------------------------------------------------------------------------


def _trigger_payload(inst="BTC-USDT-SWAP", side="sell", pos_side="long", sz="3", px="90000", cl="TPP0000012S001"):
    return {
        "instId": inst,
        "productGroup": "Swap",
        "sz": sz,
        "side": side,
        "orderType": "market",
        "triggerPrice": px,
        "isCrossMargin": 1,
        "tdMode": "cross",
        "posSide": pos_side,
        "mrgPosition": "merge",
        "clOrdId": cl,
    }


def _trigger_client(server, timeout=2.0):
    return DeepcoinClient(
        httpx.Client(timeout=timeout), base_url=server.base_url, creds=CREDS
    )


def test_trigger_routes_require_hmac(server):
    path = "/deepcoin/trade/trigger-orders-pending"
    response = httpx.get(server.base_url + path + "?instId=BTC-USDT-SWAP&instType=SWAP")
    assert response.status_code == 401
    assert response.json()["code"] == "50103"
    bad = _request(
        server,
        "GET",
        path,
        params={"instId": "BTC-USDT-SWAP", "instType": "SWAP"},
        headers=_signed_headers(
            "GET",
            path + "?instId=BTC-USDT-SWAP&instType=SWAP",
            "",
            **{"DC-ACCESS-SIGN": "AAAA"},
        ),
    )
    assert bad.status_code == 401
    assert bad.json()["code"] == "50111"
    ok = _request(
        server,
        "GET",
        path,
        params={"instId": "BTC-USDT-SWAP", "instType": "SWAP"},
    )
    assert ok.status_code == 200
    assert ok.json()["data"] == []


def test_trigger_create_validation_and_duplicate_clordid(server):
    client = _trigger_client(server)
    # 缺 InstId / 非整数 sz / 非正 triggerPrice / 错误 orderType 等 -> 51000
    bad_cases = [
        _trigger_payload(inst=""),
        _trigger_payload(sz="0"),
        _trigger_payload(sz="1.5"),
        _trigger_payload(px="0"),
        dict(_trigger_payload(), orderType="limit"),
        dict(_trigger_payload(), tdMode="isolated"),
        dict(_trigger_payload(), mrgPosition="split"),
        _trigger_payload(side="hold"),
        _trigger_payload(pos_side="net"),
        dict(_trigger_payload(), clOrdId="bad-id"),
    ]
    for index, payload in enumerate(bad_cases):
        if payload.get("clOrdId") in ("", "bad-id"):
            continue
    for index, payload in enumerate(bad_cases):
        if payload.get("clOrdId") == "bad-id":
            continue
        payload = dict(payload)
        payload["clOrdId"] = f"TPP0000012S{index:03d}"
        result = client.place_trigger_order(payload)
        assert isinstance(result, Rejected), payload
        assert result.code == "51000", payload
    assert len(server.trigger_orders) == 0

    good = _trigger_payload(cl="TPP0000012S001")
    first = client.place_trigger_order(good)
    assert isinstance(first, Accepted)
    second = client.place_trigger_order(good)
    assert isinstance(second, Rejected)
    assert second.code == "52001"
    assert len(server.trigger_orders) == 1
    # 普通订单路径未被污染
    assert server.orders == {}


def test_trigger_pending_history_fields_and_echo_switch(server):
    client = _trigger_client(server)
    accepted = client.place_trigger_order(_trigger_payload())
    assert isinstance(accepted, Accepted)
    pending = client.list_trigger_pending("BTC-USDT-SWAP")
    assert isinstance(pending, ReadResult)
    assert len(pending.data) == 1
    row = pending.data[0]
    assert {
        "instType",
        "instId",
        "ordId",
        "triggerPx",
        "ordPx",
        "sz",
        "ordType",
        "side",
        "posSide",
        "tdMode",
        "triggerOrderType",
        "triggerPxType",
        "lever",
        "cTime",
        "uTime",
        "clOrdId",
    }.issubset(set(row))
    assert row["ordId"] == accepted.venue_order_id
    assert row["triggerPx"] == "90000"
    assert row["sz"] == "3"
    assert row["side"] == "sell"
    assert row["posSide"] == "long"
    assert row["clOrdId"] == "TPP0000012S001"

    server.set_trigger_echo_client_order_id(False)
    pending2 = client.list_trigger_pending("BTC-USDT-SWAP")
    assert "clOrdId" not in pending2.data[0]
    server.set_trigger_echo_client_order_id(True)
    assert client.list_trigger_pending("BTC-USDT-SWAP").data[0]["clOrdId"] == "TPP0000012S001"

    # 撤单后进入历史，triggerTime=0，clOrdId 按开关回显
    cancelled = client.cancel_trigger_order("BTC-USDT-SWAP", accepted.venue_order_id)
    assert isinstance(cancelled, Accepted)
    assert client.list_trigger_pending("BTC-USDT-SWAP").data == []
    history = client.list_trigger_history("BTC-USDT-SWAP")
    assert isinstance(history, ReadResult)
    assert len(history.data) == 1
    hrow = history.data[0]
    assert {
        "instType",
        "instId",
        "ordId",
        "px",
        "sz",
        "triggerPx",
        "triggerPxType",
        "ordType",
        "side",
        "posSide",
        "tdMode",
        "lever",
        "triggerTime",
        "uTime",
        "cTime",
        "errorCode",
        "errorMsg",
        "clOrdId",
    }.issubset(set(hrow))
    assert hrow["triggerTime"] == "0"
    again = client.cancel_trigger_order("BTC-USDT-SWAP", accepted.venue_order_id)
    assert isinstance(again, Rejected) and again.code == "24"


def test_trigger_four_combinations_generate_same_ordid_fill_and_history(server):
    client = _trigger_client(server)
    cases = [
        # (direction, leg, side, posSide, trigger, hit_last, miss_last)
        ("LONG", "S", "sell", "long", "90000", "89999", "90001"),
        ("LONG", "T", "sell", "long", "110000", "110001", "109999"),
        ("SHORT", "S", "buy", "short", "110000", "110001", "109999"),
        ("SHORT", "T", "buy", "short", "90000", "89999", "90001"),
    ]
    for index, (_dir, marker, side, pos_side, trigger, hit, miss) in enumerate(cases, start=1):
        cl = f"TPP0000012{marker}{index:03d}"
        accepted = client.place_trigger_order(
            _trigger_payload(side=side, pos_side=pos_side, px=trigger, cl=cl)
        )
        assert isinstance(accepted, Accepted)
        # 不触发区间
        assert server.tick(miss, "BTC-USDT-SWAP") == []
        # 触发
        triggered = server.tick(hit, "BTC-USDT-SWAP")
        assert len(triggered) == 1, (index, hit)
        info = triggered[0]
        assert info["ordId"] == accepted.venue_order_id
        assert info["clOrdId"] == cl
        order = server.orders[info["ordId"]]
        assert order["ordId"] == accepted.venue_order_id
        assert order["clOrdId"] == cl
        assert order["state"] == "filled"
        assert order["side"] == side
        assert order["posSide"] == pos_side
        assert order["accFillSz"] == "3"
        # 成交可经 /deepcoin/trade/fills 查询
        fills = client.list_fills("BTC-USDT-SWAP", ord_id=accepted.venue_order_id)
        assert isinstance(fills, ReadResult)
        assert len(fills.data) == 1
        fill = fills.data[0]
        assert fill["ordId"] == accepted.venue_order_id
        assert fill["clOrdId"] == cl
        assert Decimal(fill["fillSz"]) == Decimal("3")
        assert Decimal(fill["fillPx"]) == Decimal(hit)
        assert Decimal(fill["fee"]) > 0
        # 触发单移入历史并置 triggerTime，挂单列表不再有
        history = client.list_trigger_history("BTC-USDT-SWAP")
        row = next(r for r in history.data if r["ordId"] == accepted.venue_order_id)
        assert int(row["triggerTime"]) > 0
        assert all(
            r["ordId"] != accepted.venue_order_id
            for r in client.list_trigger_pending("BTC-USDT-SWAP").data
        )
        # 已触发不可撤
        rejected = client.cancel_trigger_order("BTC-USDT-SWAP", accepted.venue_order_id)
        assert isinstance(rejected, Rejected) and rejected.code == "24"


def test_trigger_partial_fill_tick_then_fill_order_completes(server):
    client = _trigger_client(server)
    cl = "TPP0000012S100"
    accepted = client.place_trigger_order(_trigger_payload(cl=cl, px="90000"))
    assert isinstance(accepted, Accepted)
    triggered = server.tick("89000", "BTC-USDT-SWAP", contracts=1)
    assert len(triggered) == 1
    assert server.orders[accepted.venue_order_id]["state"] == "partially_filled"
    history = client.list_trigger_history("BTC-USDT-SWAP")
    assert int(history.data[0]["triggerTime"]) > 0
    second = server.fill_order(cl, 2, "89000")
    assert second["fillSz"] == "2"
    assert server.orders[accepted.venue_order_id]["state"] == "filled"


def test_trigger_scripted_failures_and_timeout_created(server):
    client = _trigger_client(server, timeout=1.0)
    # reject 指定业务码
    server.set_trigger_behavior("reject:44", "TPP0000012S200")
    rejected = client.place_trigger_order(_trigger_payload(cl="TPP0000012S200"))
    assert isinstance(rejected, Rejected)
    assert rejected.code == "44"
    assert "TPP0000012S200" not in server.trigger_orders_by_cl

    server.set_trigger_behavior("reject:31", "TPP0000012S201")
    rejected31 = client.place_trigger_order(_trigger_payload(cl="TPP0000012S201"))
    assert isinstance(rejected31, Rejected) and rejected31.code == "31"

    server.set_trigger_behavior("http500", "TPP0000012S202")
    assert isinstance(
        client.place_trigger_order(_trigger_payload(cl="TPP0000012S202")), Unknown
    )

    server.set_trigger_behavior("disconnect", "TPP0000012S203")
    assert isinstance(
        client.place_trigger_order(_trigger_payload(cl="TPP0000012S203")), Unknown
    )
    assert "TPP0000012S203" not in server.trigger_orders_by_cl

    server.set_trigger_behavior("timeout", "TPP0000012S204")
    server.timeout_hold_sec = 0.25
    short_client = _trigger_client(server, timeout=0.05)
    timed_out = short_client.place_trigger_order(_trigger_payload(cl="TPP0000012S204"))
    assert isinstance(timed_out, Unknown)
    assert timed_out.reason == "TIMEOUT"
    # 超时但已创建：可在挂单列表查到
    pending = client.list_trigger_pending("BTC-USDT-SWAP")
    assert any(row["clOrdId"] == "TPP0000012S204" for row in pending.data)


def test_trigger_external_cancel_control_and_cancel_scripted(server):
    client = _trigger_client(server, timeout=1.0)
    accepted = client.place_trigger_order(_trigger_payload(cl="TPP0000012S300"))
    assert isinstance(accepted, Accepted)
    # 控制方法模拟外部撤腿
    public = server.cancel_trigger_order(accepted.venue_order_id)
    assert public is not None and public["triggerTime"] == "0"
    assert client.list_trigger_pending("BTC-USDT-SWAP").data == []
    assert server.tick("80000", "BTC-USDT-SWAP") == []

    # 撤单 timeout：服务端不撤单且无响应 -> Unknown，仍挂单
    accepted2 = client.place_trigger_order(_trigger_payload(cl="TPP0000012S301"))
    server.set_trigger_cancel_behavior("timeout", accepted2.venue_order_id)
    server.timeout_hold_sec = 0.25
    short_client = _trigger_client(server, timeout=0.05)
    unknown = short_client.cancel_trigger_order("BTC-USDT-SWAP", accepted2.venue_order_id)
    assert isinstance(unknown, Unknown)
    assert any(
        row["ordId"] == accepted2.venue_order_id
        for row in client.list_trigger_pending("BTC-USDT-SWAP").data
    )

    # 撤单 reject 指定码
    accepted3 = client.place_trigger_order(_trigger_payload(cl="TPP0000012S302"))
    server.set_trigger_cancel_behavior("reject:24", accepted3.venue_order_id)
    rejected = client.cancel_trigger_order("BTC-USDT-SWAP", accepted3.venue_order_id)
    assert isinstance(rejected, Rejected) and rejected.code == "24"


def test_trigger_invalid_clordid_rejected_51000(server):
    client = _trigger_client(server)
    rejected = client.place_trigger_order(_trigger_payload(cl="bad-id"))
    assert isinstance(rejected, Rejected)
    assert rejected.code == "51000"
    assert server.trigger_orders == {}
    # 支持 set_trigger_behavior("reject", code=...) 指定业务码
    server.set_trigger_behavior("reject", "TPP0000012S401", code="36", msg="InsufficientMoney:-1")
    rejected2 = client.place_trigger_order(_trigger_payload(cl="TPP0000012S401"))
    assert isinstance(rejected2, Rejected)
    assert rejected2.code == "36"
    assert "InsufficientMoney" in rejected2.msg
