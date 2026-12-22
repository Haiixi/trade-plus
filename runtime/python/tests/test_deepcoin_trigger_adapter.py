"""Deepcoin 触发单适配器单元测试（无 PG、无外网）。

触发单字段依据 CCXT 源码 e6fea731 推断；真实触发单行为未在真实环境验证。
"""

from __future__ import annotations

import json

import httpx
import pytest

from tradepulse_runtime.execution_engine import deepcoin
from tradepulse_runtime.execution_engine.deepcoin import (
    Accepted,
    DeepcoinClient,
    DeepcoinCredentials,
    ReadFailed,
    ReadResult,
    Rejected,
    Unknown,
    UnsupportedOrderCombo,
)

SECRET = "r20-test-secret-key"
CREDS = DeepcoinCredentials("r20-test-key", SECRET, "r20-test-passphrase")

EXPECTED_TRIGGER_KEYS = {
    "instId",
    "productGroup",
    "sz",
    "side",
    "orderType",
    "triggerPrice",
    "isCrossMargin",
    "tdMode",
    "posSide",
    "mrgPosition",
    "clOrdId",
}


@pytest.fixture(autouse=True)
def _fast_throttle(monkeypatch):
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    deepcoin.reset_throttle()
    yield
    deepcoin.reset_throttle()


class _CaptureTransport:
    def __init__(self, responses):
        self.requests: list[httpx.Request] = []
        self._responses = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self._responses.pop(0) if self._responses else httpx.Response(
            200, json={"code": "0", "msg": "", "data": []}
        )
        if callable(item):
            return item(request)
        return item


# ---------------------------------------------------------------------------
# 纯函数：payload / 取整 / 校验 / 触发规则 / 拒绝分类
# ---------------------------------------------------------------------------


def test_trigger_payload_exact_keys_and_direction_rounding():
    payload = deepcoin.build_trigger_order_payload(
        "BTC-USDT-SWAP",
        "sell",
        "long",
        3,
        "90000.05",
        client_order_id="TPP0000012S001",
        tick_sz="0.1",
    )
    assert set(payload) == EXPECTED_TRIGGER_KEYS
    assert "instType" not in payload
    assert "triggerPxType" not in payload
    assert "price" not in payload
    assert payload == {
        "instId": "BTC-USDT-SWAP",
        "productGroup": "Swap",
        "sz": "3",
        "side": "sell",
        "orderType": "market",
        "triggerPrice": "90000.1",  # sell 向上取整
        "isCrossMargin": 1,
        "tdMode": "cross",
        "posSide": "long",
        "mrgPosition": "merge",
        "clOrdId": "TPP0000012S001",
    }
    short_payload = deepcoin.build_trigger_order_payload(
        "ETH-USDT-SWAP",
        "buy",
        "short",
        2,
        "2999.99",
        client_order_id="TPP0000012T001",
        tick_sz="0.01",
    )
    assert short_payload["side"] == "buy"
    assert short_payload["posSide"] == "short"
    assert short_payload["triggerPrice"] == "2999.99"
    down = deepcoin.build_trigger_order_payload(
        "ETH-USDT-SWAP",
        "buy",
        "short",
        2,
        "2999.999",
        client_order_id="TPP0000012T001",
        tick_sz="0.01",
    )
    assert down["triggerPrice"] == "2999.99"  # buy 向下取整


@pytest.mark.parametrize(
    "kwargs",
    [
        {"inst_id": "", "side": "sell", "pos_side": "long"},
        {"inst_id": "BTC-USDT-SWAP", "side": "hold", "pos_side": "long"},
        {"inst_id": "BTC-USDT-SWAP", "side": "sell", "pos_side": "both"},
        {"inst_id": "BTC-USDT-SWAP", "side": "sell", "pos_side": "long", "contracts": 0},
        {"inst_id": "BTC-USDT-SWAP", "side": "sell", "pos_side": "long", "contracts": "1.5"},
        {"inst_id": "BTC-USDT-SWAP", "side": "sell", "pos_side": "long", "client_order_id": "bad-id"},
        {"inst_id": "BTC-USDT-SWAP", "side": "sell", "pos_side": "long", "client_order_id": "abc"},
        {"inst_id": "BTC-USDT-SWAP", "side": "sell", "pos_side": "long", "trigger_price": "-1"},
        {"inst_id": "BTC-USDT-SWAP", "side": "sell", "pos_side": "long", "tick_sz": "0"},
    ],
)
def test_trigger_payload_validation_rejects_invalid_inputs(kwargs):
    base = {
        "inst_id": "BTC-USDT-SWAP",
        "side": "sell",
        "pos_side": "long",
        "contracts": 3,
        "trigger_price": "90000",
        "client_order_id": "TPP0000012S001",
        "tick_sz": "0.1",
    }
    base.update(kwargs)
    with pytest.raises((ValueError, UnsupportedOrderCombo)):
        deepcoin.build_trigger_order_payload(
            base["inst_id"],
            base["side"],
            base["pos_side"],
            base["contracts"],
            base["trigger_price"],
            client_order_id=base["client_order_id"],
            tick_sz=base["tick_sz"],
        )


def test_validate_trigger_client_order_id():
    for good in ("ABCDEF", "TPP0000012S001", "A1" * 10):
        assert deepcoin.validate_trigger_client_order_id(good) is True
    for bad in ("", "abc", "ABCDEFG-", "A" * 21, None, 123, "abcdef"):
        assert deepcoin.validate_trigger_client_order_id(bad) is False


def test_trigger_hit_four_combinations_and_boundaries():
    # 四参数默认规则：sell 跌到触发、buy 涨到触发
    assert deepcoin.trigger_hit("sell", "long", "90000", "90000") is True
    assert deepcoin.trigger_hit("sell", "long", "90000", "89999.9") is True
    assert deepcoin.trigger_hit("sell", "long", "90000", "90000.1") is False
    assert deepcoin.trigger_hit("buy", "short", "110000", "110000") is True
    assert deepcoin.trigger_hit("buy", "short", "110000", "110000.1") is True
    assert deepcoin.trigger_hit("buy", "short", "110000", "109999.9") is False
    # LONG × 止损/止盈
    assert deepcoin.trigger_hit(
        "sell", "long", "90000", "90000", leg_type="STOP_LOSS"
    )
    assert not deepcoin.trigger_hit(
        "sell", "long", "90000", "90001", leg_type="STOP_LOSS"
    )
    assert deepcoin.trigger_hit(
        "sell", "long", "110000", "110000", leg_type="TAKE_PROFIT"
    )
    assert not deepcoin.trigger_hit(
        "sell", "long", "110000", "109999", leg_type="TAKE_PROFIT"
    )
    # SHORT × 止损/止盈（相反）
    assert deepcoin.trigger_hit(
        "buy", "short", "110000", "110000", leg_type="STOP_LOSS"
    )
    assert not deepcoin.trigger_hit(
        "buy", "short", "110000", "109999", leg_type="STOP_LOSS"
    )
    assert deepcoin.trigger_hit(
        "buy", "short", "90000", "90000", leg_type="TAKE_PROFIT"
    )
    assert not deepcoin.trigger_hit(
        "buy", "short", "90000", "90001", leg_type="TAKE_PROFIT"
    )
    with pytest.raises(UnsupportedOrderCombo):
        deepcoin.trigger_hit("hold", "long", "1", "1")
    with pytest.raises(ValueError):
        deepcoin.trigger_hit("sell", "long", "1", "x")


def test_classify_rejection_table():
    retryable = {"31", "36", 31, 36}
    non_retryable = {
        "24",
        "44",
        "49",
        "194",
        "195",
        "199",
        "100010",
        "51000",
        "",
        None,
    }
    for code in retryable:
        assert deepcoin.classify_rejection(code) is True
    for code in non_retryable:
        assert deepcoin.classify_rejection(code) is False


# ---------------------------------------------------------------------------
# 客户端方法：签名覆盖 body、路径/查询串、响应分类、翻页
# ---------------------------------------------------------------------------


def test_signature_and_paths_for_trigger_methods():
    body = {
        "instId": "BTC-USDT-SWAP",
        "productGroup": "Swap",
        "sz": "3",
        "side": "sell",
        "orderType": "market",
        "triggerPrice": "90000",
        "isCrossMargin": 1,
        "tdMode": "cross",
        "posSide": "long",
        "mrgPosition": "merge",
        "clOrdId": "TPP0000012S001",
    }
    transport = _CaptureTransport(
        [
            httpx.Response(
                200,
                json={
                    "code": "0",
                    "msg": "",
                    "data": {"ordId": "9001", "clOrdId": "TPP0000012S001", "sCode": "0", "sMsg": ""},
                },
            ),
            httpx.Response(
                200,
                json={"code": "0", "msg": "", "data": []},
            ),
            httpx.Response(
                200,
                json={"code": "0", "msg": "", "data": [{"ordId": "9001", "triggerTime": "0"}]},
            ),
            httpx.Response(
                200,
                json={
                    "code": "0",
                    "msg": "",
                    "data": {"ordId": "9001", "sCode": "0", "sMsg": ""},
                },
            ),
        ]
    )
    client = DeepcoinClient(
        httpx.Client(transport=httpx.MockTransport(transport)),
        base_url="http://127.0.0.1:1",
        creds=CREDS,
    )
    accepted = client.place_trigger_order(body)
    assert isinstance(accepted, Accepted)
    assert accepted.venue_order_id == "9001"
    req = transport.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/deepcoin/trade/trigger-order"
    raw_body = req.content.decode("utf-8")
    assert json.loads(raw_body) == body
    headers = req.headers
    timestamp = headers["DC-ACCESS-TIMESTAMP"]
    assert headers["DC-ACCESS-KEY"] == "r20-test-key"
    assert headers["DC-ACCESS-PASSPHRASE"] == "r20-test-passphrase"
    assert headers["DC-ACCESS-SIGN"] == deepcoin.sign(
        SECRET, timestamp, "POST", "/deepcoin/trade/trigger-order", raw_body
    )
    # GET 触发挂单：instId/instType/limit/index
    assert isinstance(client.trigger_pending_page("BTC-USDT-SWAP", 2), deepcoin.PageResult)
    pending_req = transport.requests[1]
    assert pending_req.method == "GET"
    assert pending_req.url.path == "/deepcoin/trade/trigger-orders-pending"
    assert "instId=BTC-USDT-SWAP" in str(pending_req.url)
    assert "instType=SWAP" in str(pending_req.url)
    assert "index=2" in str(pending_req.url)
    # GET 触发历史：after 游标
    page = client.trigger_history_page("BTC-USDT-SWAP", after="9001")
    assert isinstance(page, deepcoin.HistoryPage)
    assert page.last_ord_id == "9001"
    history_req = transport.requests[2]
    assert history_req.url.path == "/deepcoin/trade/trigger-orders-history"
    assert "after=9001" in str(history_req.url)
    # 撤单
    cancelled = client.cancel_trigger_order("BTC-USDT-SWAP", "9001")
    assert isinstance(cancelled, Accepted)
    cancel_req = transport.requests[3]
    assert cancel_req.method == "POST"
    assert cancel_req.url.path == "/deepcoin/trade/cancel-trigger-order"
    assert json.loads(cancel_req.content.decode("utf-8")) == {
        "instId": "BTC-USDT-SWAP",
        "ordId": "9001",
    }


def test_place_trigger_order_classification_accepted_rejected_unknown():
    transport = _CaptureTransport(
        [
            httpx.Response(
                200,
                json={"code": "0", "msg": "", "data": {"ordId": "1", "sCode": "0"}},
            ),
            httpx.Response(
                200,
                json={
                    "code": "0",
                    "msg": "",
                    "data": {"ordId": "", "sCode": "31", "sMsg": "NotEnoughPositionToClose:Position=0"},
                },
            ),
            httpx.Response(500, text="Internal Server Error"),
            httpx.Response(200, text="not-json"),
            httpx.Response(
                200,
                json={"code": "0", "msg": "", "data": {"sCode": "0"}},
            ),
            httpx.Response(200, json={"code": "0", "msg": "", "data": {}}),
        ]
    )
    client = DeepcoinClient(
        httpx.Client(transport=httpx.MockTransport(transport)),
        base_url="http://127.0.0.1:1",
        creds=CREDS,
    )
    payload = {"clOrdId": "TPP0000012S001"}
    first = client.place_trigger_order(payload)
    assert isinstance(first, Accepted)
    second = client.place_trigger_order(payload)
    assert isinstance(second, Rejected) and second.code == "31"
    third = client.place_trigger_order(payload)
    assert isinstance(third, Unknown) and third.reason == "HTTP_500"
    fourth = client.place_trigger_order(payload)
    assert isinstance(fourth, Unknown)
    fifth = client.place_trigger_order(payload)
    assert isinstance(fifth, Unknown) and fifth.reason == "MISSING_ORD_ID"
    sixth = client.place_trigger_order(payload)
    assert isinstance(sixth, Unknown) and sixth.reason == "MISSING_SCODE"


def test_trigger_pending_pagination_and_history_cursor():
    page1 = [
        {"ordId": str(1000 + i), "clOrdId": "TPP0000012S001"} for i in range(100)
    ]
    page2 = [{"ordId": "1100", "clOrdId": "TPP0000012T001"}]
    transport = _CaptureTransport(
        [
            httpx.Response(200, json={"code": "0", "msg": "", "data": page1}),
            httpx.Response(200, json={"code": "0", "msg": "", "data": page2}),
        ]
    )
    client = DeepcoinClient(
        httpx.Client(transport=httpx.MockTransport(transport)),
        base_url="http://127.0.0.1:1",
        creds=CREDS,
    )
    pending = client.list_trigger_pending("BTC-USDT-SWAP")
    assert isinstance(pending, ReadResult)
    assert len(pending.data) == 101
    assert "index=1" in str(transport.requests[0].url)
    assert "index=2" in str(transport.requests[1].url)
    # 历史翻页：第一页满 100，第二页按 after 游标返回且 ordId 去重
    hpage1 = [{"ordId": str(2000 - i), "triggerTime": "0"} for i in range(100)]
    hpage2 = [{"ordId": "1900", "triggerTime": "1"}, {"ordId": "2000", "triggerTime": "0"}]
    transport2 = _CaptureTransport(
        [
            httpx.Response(200, json={"code": "0", "msg": "", "data": hpage1}),
            httpx.Response(200, json={"code": "0", "msg": "", "data": hpage2}),
        ]
    )
    client2 = DeepcoinClient(
        httpx.Client(transport=httpx.MockTransport(transport2)),
        base_url="http://127.0.0.1:1",
        creds=CREDS,
    )
    history = client2.list_trigger_history("BTC-USDT-SWAP")
    assert isinstance(history, ReadResult)
    assert len(history.data) == 101
    assert "after=1901" in str(transport2.requests[1].url)


def test_trigger_read_failures_are_read_failed():
    transport = _CaptureTransport(
        [
            httpx.Response(500, text="boom"),
            httpx.Response(200, json={"code": "0", "msg": "", "data": {}}),
            httpx.Response(200, json={"code": "0", "msg": "", "data": [{"noOrdId": 1}]}),
        ]
    )
    client = DeepcoinClient(
        httpx.Client(transport=httpx.MockTransport(transport)),
        base_url="http://127.0.0.1:1",
        creds=CREDS,
    )
    assert isinstance(client.list_trigger_pending("BTC-USDT-SWAP"), ReadFailed)
    assert isinstance(client.trigger_pending_page("BTC-USDT-SWAP"), ReadFailed)
    assert isinstance(client.trigger_history_page("BTC-USDT-SWAP"), ReadFailed)


def test_cancel_trigger_order_classification():
    transport = _CaptureTransport(
        [
            httpx.Response(
                200,
                json={"code": "0", "msg": "", "data": {"ordId": "1", "sCode": "0"}},
            ),
            httpx.Response(
                200,
                json={
                    "code": "0",
                    "msg": "",
                    "data": {"ordId": "1", "sCode": "24", "sMsg": "OrderNotFound:1"},
                },
            ),
            httpx.Response(503, text="unavailable"),
        ]
    )
    client = DeepcoinClient(
        httpx.Client(transport=httpx.MockTransport(transport)),
        base_url="http://127.0.0.1:1",
        creds=CREDS,
    )
    assert isinstance(client.cancel_trigger_order("BTC-USDT-SWAP", "1"), Accepted)
    rejected = client.cancel_trigger_order("BTC-USDT-SWAP", "1")
    assert isinstance(rejected, Rejected) and rejected.code == "24"
    unknown = client.cancel_trigger_order("BTC-USDT-SWAP", "1")
    assert isinstance(unknown, Unknown) and unknown.reason == "HTTP_503"


def test_trigger_module_docstring_records_ccxt_evidence_and_unverified():
    assert "e6fea731" in (deepcoin.__doc__ or "")
    assert "未在真实环境验证" in (deepcoin.__doc__ or "")
    assert "e6fea731" in (DeepcoinClient.__doc__ or "")
