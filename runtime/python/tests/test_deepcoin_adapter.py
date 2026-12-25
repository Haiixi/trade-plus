"""Deepcoin 适配器单元测试：签名、请求体、张数/价格、客户端分类、日志脱敏。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest

from tradepulse_runtime.execution_engine import deepcoin
from tradepulse_runtime.execution_engine.deepcoin import (
    Accepted,
    DeepcoinClient,
    DeepcoinCredentials,
    InstrumentNotMapped,
    OrderSizeError,
    ReadFailed,
    ReadResult,
    Rejected,
    Unknown,
    UnsupportedOrderCombo,
    UnsupportedQueryValue,
)

SECRET = "r20-test-secret-key"
TS = "2026-12-20T12:00:00.123Z"
CREDS = DeepcoinCredentials("r20-test-key", SECRET, "r20-test-passphrase")

EXPECTED_INSTRUMENT_MAP = {
    "BINANCE:SWAP:BTC-USDT": "BTC-USDT-SWAP",
    "BINANCE:SWAP:ETH-USDT": "ETH-USDT-SWAP",
}
EXPECTED_COMBO_MAP = {
    ("LONG", "OPEN"): ("buy", "long"),
    ("LONG", "CLOSE"): ("sell", "long"),
    ("SHORT", "OPEN"): ("sell", "short"),
    ("SHORT", "CLOSE"): ("buy", "short"),
}


@pytest.fixture(autouse=True)
def _fast_throttle(monkeypatch):
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    deepcoin.reset_throttle()
    yield
    deepcoin.reset_throttle()


def _spec(**overrides):
    base = {
        "ctVal": "0.001",
        "ctValCcy": "BTC",
        "lotSz": "1",
        "minSz": "1",
        "tickSz": "0.1",
        "maxMktSz": "200000",
        "maxLmtSz": "200000",
        "lever": "125",
        "state": "live",
        "quoteCcy": "USDT",
        "ctType": "linear",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# 签名 / 时间戳 / 查询串
# ---------------------------------------------------------------------------


def test_signature_vectors_match_java_contract():
    assert (
        deepcoin.sign(SECRET, TS, "GET", "/deepcoin/account/uid", "")
        == "gfewUSG3mMPAJxb7pGAuKAfh27E7ESPRCN70w+DlpC4="
    )
    assert (
        deepcoin.sign(
            SECRET,
            TS,
            "GET",
            "/deepcoin/account/positions?instId=BTC-USDT-SWAP&instType=SWAP",
            "",
        )
        == "opoj3qtfqvd8q3wGxOJAH+6OubaPSoip6N9k9m6ZhxU="
    )
    body = (
        '{"clOrdId":"TP000000123ABC000000456","instId":"BTC-USDT-SWAP",'
        '"mrgPosition":"merge","ordType":"market","posSide":"long",'
        '"side":"buy","sz":"3","tdMode":"cross"}'
    )
    assert (
        deepcoin.sign(SECRET, TS, "POST", "/deepcoin/trade/order", body)
        == "QaKyJThLECTdvHYevV52hR2qP7F7IoxK4gMoFqnVxMo="
    )


def test_iso_timestamp_millisecond_utc():
    moment = datetime(2026, 12, 20, 12, 0, 0, 123456, tzinfo=timezone.utc)
    assert deepcoin.iso_timestamp(moment) == "2026-12-20T12:00:00.123Z"
    naive = datetime(2026, 12, 20, 12, 0, 0, 5000)
    assert deepcoin.iso_timestamp(naive) == "2026-12-20T12:00:00.005Z"


def test_canonical_query_sorts_and_rejects_unquoted_chars():
    assert deepcoin.canonical_query({}) == ""
    assert (
        deepcoin.canonical_query(
            {"instId": "BTC-USDT-SWAP", "index": 1, "limit": 100}
        )
        == "index=1&instId=BTC-USDT-SWAP&limit=100"
    )
    assert deepcoin.canonical_query({"a": "", "b": "x.y_z~-"}) == "a=&b=x.y_z~-"
    for bad in ("has space", "a/b", "a&b", "a=b", "中文"):
        with pytest.raises(UnsupportedQueryValue) as exc:
            deepcoin.canonical_query({"k": bad})
        assert exc.value.code == "UNSUPPORTED_QUERY_VALUE"
    with pytest.raises(UnsupportedQueryValue):
        deepcoin.canonical_query({"k": None})


# ---------------------------------------------------------------------------
# 映射表 / 请求体 / 张数 / 价格
# ---------------------------------------------------------------------------


def test_python_tables_match_java_contract_literals():
    assert deepcoin.INSTRUMENT_MAP == EXPECTED_INSTRUMENT_MAP
    assert deepcoin.ORDER_COMBO_MAP == EXPECTED_COMBO_MAP


def test_build_order_payload_four_combos_fixed_fields():
    expected_bodies = {
        ("LONG", "OPEN"): ("buy", "long"),
        ("LONG", "CLOSE"): ("sell", "long"),
        ("SHORT", "OPEN"): ("sell", "short"),
        ("SHORT", "CLOSE"): ("buy", "short"),
    }
    for (direction, effect), (side, pos_side) in expected_bodies.items():
        payload = deepcoin.build_order_payload(
            market_instrument_id="BINANCE:SWAP:BTC-USDT",
            direction=direction,
            position_effect=effect,
            order_type="MARKET",
            contracts=Decimal("3"),
            cl_ord_id="TP000000001000000001",
        )
        assert payload == {
            "instId": "BTC-USDT-SWAP",
            "tdMode": "cross",
            "side": side,
            "posSide": pos_side,
            "mrgPosition": "merge",
            "ordType": "market",
            "sz": "3",
            "clOrdId": "TP000000001000000001",
        }
        for forbidden in ("reduceOnly", "ccy", "tgtCcy", "tag"):
            assert forbidden not in payload


def test_build_order_payload_limit_adds_rounded_px_and_formats_integer_sz():
    payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:ETH-USDT",
        direction="SHORT",
        position_effect="OPEN",
        order_type="LIMIT",
        contracts=Decimal("12.0"),
        cl_ord_id="TP000000001000000002",
        limit_price=Decimal("3000.1200"),
    )
    assert payload == {
        "instId": "ETH-USDT-SWAP",
        "tdMode": "cross",
        "side": "sell",
        "posSide": "short",
        "mrgPosition": "merge",
        "ordType": "limit",
        "sz": "12",
        "clOrdId": "TP000000001000000002",
        "px": "3000.12",
    }
    assert "reduceOnly" not in payload
    assert "ccy" not in payload
    assert "tgtCcy" not in payload
    assert "tag" not in payload


def test_build_order_payload_rejects_unmapped_or_bad_combo():
    with pytest.raises(InstrumentNotMapped) as exc:
        deepcoin.build_order_payload(
            market_instrument_id="BINANCE:SPOT:BTCUSDT",
            direction="LONG",
            position_effect="OPEN",
            order_type="MARKET",
            contracts=1,
            cl_ord_id="TP000000001000000003",
        )
    assert exc.value.code == "INSTRUMENT_NOT_MAPPED"
    with pytest.raises(UnsupportedOrderCombo):
        deepcoin.build_order_payload(
            market_instrument_id="BINANCE:SWAP:BTC-USDT",
            direction="LONG",
            position_effect="OPEN",
            order_type="STOP",
            contracts=1,
            cl_ord_id="TP000000001000000003",
        )
    with pytest.raises(ValueError):
        deepcoin.build_order_payload(
            market_instrument_id="BINANCE:SWAP:BTC-USDT",
            direction="LONG",
            position_effect="OPEN",
            order_type="LIMIT",
            contracts=1,
            cl_ord_id="TP000000001000000003",
        )


def test_contracts_from_base_qty_floors_and_checks_bounds():
    # 0.0039 / 0.001 = 3.9 -> 向下取整 3，绝不四舍五入成 4。
    assert deepcoin.contracts_from_base_qty("0.0039", "0.001", "1", "1", "200000") == Decimal("3")
    assert deepcoin.contracts_from_base_qty("0.003", "0.001", "1", "1", "200000") == Decimal("3")
    with pytest.raises(OrderSizeError) as exc:
        deepcoin.contracts_from_base_qty("0.0009", "0.001", "1", "1", "200000")
    assert exc.value.code == "SIZE_BELOW_MIN"
    with pytest.raises(OrderSizeError) as exc:
        deepcoin.contracts_from_base_qty("0.003", "0.001", "1", "1", "2")
    assert exc.value.code == "SIZE_ABOVE_MAX"
    for bad in (("0.003", "0", "1", "1", "10"), ("0.003", "0.001", "0", "1", "10")):
        with pytest.raises(OrderSizeError) as exc:
            deepcoin.contracts_from_base_qty(*bad)
        assert exc.value.code == "INSTRUMENT_SPEC_INVALID"
    with pytest.raises(OrderSizeError) as exc:
        deepcoin.contracts_from_base_qty("0.0015", "0.001", "0.5", "1", "10")
    assert exc.value.code == "INSTRUMENT_SPEC_INVALID"


def test_parse_instrument_spec_rejects_invalid_specs():
    spec = deepcoin.parse_instrument_spec(_spec())
    assert spec.ct_val == Decimal("0.001")
    assert spec.max_mkt_sz == Decimal("200000")
    for overrides in (
        {"ctVal": "0"},
        {"minSz": "-1"},
        {"state": "suspend"},
        {"quoteCcy": "USDC"},
        {"ctType": "inverse"},
        {"maxLmtSz": None},
    ):
        with pytest.raises(OrderSizeError) as exc:
            deepcoin.parse_instrument_spec(_spec(**overrides))
        assert exc.value.code == "INSTRUMENT_SPEC_INVALID"


def test_round_price_buy_rounds_down_sell_rounds_up():
    assert deepcoin.round_price("100000.15", "0.1", "buy") == Decimal("100000.1")
    assert deepcoin.round_price("100000.15", "0.1", "sell") == Decimal("100000.2")
    assert deepcoin.round_price("100000.1", "0.1", "sell") == Decimal("100000.1")
    assert deepcoin.round_price("3000.129", "0.01", "buy") == Decimal("3000.12")
    with pytest.raises(ValueError):
        deepcoin.round_price("0", "0.1", "buy")
    with pytest.raises(ValueError):
        deepcoin.round_price("-1", "0.1", "sell")
    with pytest.raises(UnsupportedOrderCombo):
        deepcoin.round_price("1", "0.1", "hold")


def test_decimal_string_has_no_trailing_fraction_or_exponent():
    assert deepcoin.decimal_string(Decimal("3.000")) == "3"
    assert deepcoin.decimal_string(Decimal("1E+2")) == "100"
    assert deepcoin.decimal_string(Decimal("0.0010")) == "0.001"
    assert deepcoin.decimal_string(Decimal("100000.10")) == "100000.1"


# ---------------------------------------------------------------------------
# 客户端分类与签名请求
# ---------------------------------------------------------------------------


def _client(handler, creds=CREDS):
    transport = httpx.MockTransport(handler)
    return DeepcoinClient(
        httpx.Client(transport=transport), base_url="http://127.0.0.1:1", creds=creds
    )


def test_place_order_signs_actual_body_and_accepts():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(
            200,
            json={
                "code": "0",
                "msg": "",
                "data": {"ordId": "9001", "clOrdId": "TP000000001000000001", "sCode": "0"},
            },
        )

    payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=3,
        cl_ord_id="TP000000001000000001",
    )
    result = _client(handler).place_order(payload)
    assert isinstance(result, Accepted)
    assert result.venue_order_id == "9001"
    assert result.raw["data"]["clOrdId"] == "TP000000001000000001"

    request = captured["request"]
    assert request.method == "POST"
    assert request.url.path == "/deepcoin/trade/order"
    body = request.content.decode("utf-8")
    assert body == json.dumps(payload, separators=(",", ":"), sort_keys=True)
    headers = request.headers
    assert headers["DC-ACCESS-KEY"] == "r20-test-key"
    assert headers["DC-ACCESS-PASSPHRASE"] == "r20-test-passphrase"
    assert headers["Content-Type"] == "application/json"
    expected_sign = deepcoin.sign(
        SECRET, headers["DC-ACCESS-TIMESTAMP"], "POST", "/deepcoin/trade/order", body
    )
    assert headers["DC-ACCESS-SIGN"] == expected_sign
    assert deepcoin._ISO_MS_RE.fullmatch(headers["DC-ACCESS-TIMESTAMP"])


def test_place_order_rejected_by_envelope_code_and_s_code():
    def envelope_error(request):
        return httpx.Response(401, json={"code": 50111, "msg": "Invalid signature"})

    result = _client(envelope_error).place_order({"clOrdId": "TP000000001000000001"})
    assert isinstance(result, Rejected)
    assert result.code == "50111"
    assert result.msg == "Invalid signature"
    assert result.http_status == 401

    def s_code_error(request):
        return httpx.Response(
            200,
            json={
                "code": "0",
                "msg": "",
                "data": {"ordId": "", "clOrdId": "x", "sCode": "51008", "sMsg": "Insufficient balance"},
            },
        )

    result = _client(s_code_error).place_order({"clOrdId": "TP000000001000000001"})
    assert isinstance(result, Rejected)
    assert result.code == "51008"
    assert result.msg == "Insufficient balance"


def test_place_order_envelope_numeric_zero_is_compatible():
    def numeric_zero(request):
        return httpx.Response(
            200,
            json={"code": 0, "msg": "", "data": {"ordId": 77, "sCode": 0}},
        )

    result = _client(numeric_zero).place_order({"clOrdId": "TP000000001000000001"})
    assert isinstance(result, Accepted)
    assert result.venue_order_id == "77"


@pytest.mark.parametrize(
    "response_or_error",
    [
        httpx.ReadTimeout("timeout"),
        httpx.ConnectError("disconnect"),
        httpx.Response(500, json={"code": "500", "msg": "server error"}),
        httpx.Response(500, text="not json"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"code": "0", "msg": "", "data": {"ordId": "1"}}),  # missing sCode
        httpx.Response(200, json={"code": "0", "msg": "", "data": {"ordId": "", "sCode": "0"}}),
        httpx.Response(200, json={"msg": "", "data": {}}),  # missing code
    ],
)
def test_place_order_unknown_for_timeout_disconnect_500_invalid_or_missing(response_or_error):
    def handler(request):
        if isinstance(response_or_error, Exception):
            raise response_or_error
        return response_or_error

    result = _client(handler).place_order({"clOrdId": "TP000000001000000001"})
    assert isinstance(result, Unknown)
    assert result.reason


def test_read_result_and_read_failed_classification():
    def handler_ok(request):
        return httpx.Response(
            200, json={"code": 0, "msg": "", "data": [{"instId": "BTC-USDT-SWAP"}]}
        )

    outcome = _client(handler_ok).list_pending("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadResult)
    assert outcome.data == [{"instId": "BTC-USDT-SWAP"}]

    def handler_code(request):
        return httpx.Response(401, json={"code": "50113", "msg": "Invalid KEY"})

    outcome = _client(handler_code).list_pending("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadFailed)
    assert "50113" in outcome.reason

    def handler_fail(request):
        raise httpx.ConnectError("down")

    outcome = _client(handler_fail).list_history("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadFailed)


def test_get_order_falls_back_to_finish_order_by_id_and_uses_canonical_query():
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.raw_path.decode("ascii"))
        if request.url.path == "/deepcoin/trade/orderByID":
            return httpx.Response(200, json={"code": "0", "msg": "", "data": []})
        return httpx.Response(
            200,
            json={
                "code": "0",
                "msg": "",
                "data": [{"ordId": "55", "clOrdId": "TP000000001000000001", "state": "filled"}],
            },
        )

    outcome = _client(handler).get_order("BTC-USDT-SWAP", "55")
    assert isinstance(outcome, ReadResult)
    assert outcome.data[0]["state"] == "filled"
    assert paths[0] == "/deepcoin/trade/orderByID?instId=BTC-USDT-SWAP&ordId=55"
    assert paths[1] == "/deepcoin/trade/finishOrderByID?instId=BTC-USDT-SWAP&ordId=55"


def test_list_endpoints_use_expected_paths_and_query_order():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.raw_path.decode("ascii"))
        return httpx.Response(200, json={"code": "0", "msg": "", "data": []})

    client = _client(handler)
    assert isinstance(client.list_pending("BTC-USDT-SWAP"), ReadResult)
    assert isinstance(
        client.list_fills(
            "BTC-USDT-SWAP", ord_id="55", begin_ms=1000, end_ms=2000
        ),
        ReadResult,
    )
    assert isinstance(client.list_history("BTC-USDT-SWAP"), ReadResult)
    assert seen[0] == "/deepcoin/trade/v2/orders-pending?index=1&instId=BTC-USDT-SWAP&limit=100"
    assert seen[1] == (
        "/deepcoin/trade/fills?begin=1000&end=2000&instId=BTC-USDT-SWAP"
        "&instType=SWAP&limit=100&ordId=55"
    )
    assert seen[2] == (
        "/deepcoin/trade/orders-history?instId=BTC-USDT-SWAP&instType=SWAP&limit=100"
    )


def test_get_balances_and_positions_paths_and_signature():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.method,
                request.url.raw_path.decode("ascii"),
                request.headers.get("DC-ACCESS-KEY"),
                request.headers.get("DC-ACCESS-SIGN"),
            )
        )
        return httpx.Response(200, json={"code": "0", "msg": "", "data": []})

    client = _client(handler)
    assert isinstance(client.get_balances(), ReadResult)
    assert isinstance(client.get_positions(), ReadResult)
    assert isinstance(client.get_positions("BTC-USDT-SWAP"), ReadResult)
    assert seen[0][0] == "GET"
    assert seen[0][1] == "/deepcoin/account/balances?ccy=USDT&instType=SWAP"
    assert seen[1][1] == "/deepcoin/account/positions?instType=SWAP"
    assert seen[2][1] == (
        "/deepcoin/account/positions?instId=BTC-USDT-SWAP&instType=SWAP"
    )
    for _, _, key, sign in seen:
        assert key == "r20-test-key"
        assert sign


def test_list_pending_paginates_until_short_page():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        index = int(request.url.params["index"])
        limit = int(request.url.params["limit"])
        hi = 101 if index == 1 else 0
        start = (index - 1) * limit
        rows = [{"ordId": str(i), "clOrdId": f"C{i}"} for i in range(start, hi)][:limit]
        if index == 2:
            rows = [{"ordId": "101", "clOrdId": "C101"}]
        seen.append((index, limit))
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})

    outcome = _client(handler).list_pending("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadResult)
    assert len(outcome.data) == 101
    assert outcome.data[-1]["ordId"] == "101"
    assert seen == [(1, 100), (2, 100)]


def test_list_pending_stops_on_empty_page_after_full_page():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        index = int(request.url.params["index"])
        seen.append(index)
        if index == 1:
            rows = [{"ordId": str(i)} for i in range(100)]
        else:
            rows = []
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})

    outcome = _client(handler).list_pending("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadResult)
    assert len(outcome.data) == 100
    assert seen == [1, 2]


def test_list_pending_fail_closed_when_max_pages_exhausted(monkeypatch):
    monkeypatch.setattr(deepcoin, "MAX_PENDING_PAGES", 2)

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [{"ordId": str(i)} for i in range(100)]
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})

    outcome = _client(handler).list_pending("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadFailed)
    assert outcome.reason == "PAGINATION_INCOMPLETE"


def test_list_fills_time_window_split_finds_target_after_first_100():
    all_fills = [
        {
            "tradeId": str(i),
            "ordId": "55",
            "fillPx": "100000",
            "fillSz": "1",
            "ts": 1000 + i,
        }
        for i in range(1, 151)
    ]
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        begin = int(request.url.params["begin"])
        end = int(request.url.params["end"])
        limit = int(request.url.params["limit"])
        seen.append((begin, end, limit))
        rows = [
            row
            for row in all_fills
            if begin <= int(row["ts"]) <= end
        ]
        rows.sort(key=lambda row: int(row["ts"]))
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows[:limit]})

    outcome = _client(handler).list_fills(
        "BTC-USDT-SWAP", begin_ms=1, end_ms=2000
    )
    assert isinstance(outcome, ReadResult)
    assert len(outcome.data) == 150
    assert {row["tradeId"] for row in outcome.data} == {str(i) for i in range(1, 151)}
    assert "150" in {row["tradeId"] for row in outcome.data}
    assert len(seen) >= 3  # 首次页满后进行时间窗二分
    assert all(limit == 100 for _, _, limit in seen)


def test_list_fills_rejects_row_ts_outside_window():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "code": "0",
                "msg": "",
                "data": [{"tradeId": "t1", "ts": 500}],
            },
        )

    outcome = _client(handler).list_fills(
        "BTC-USDT-SWAP", begin_ms=1000, end_ms=2000
    )
    assert isinstance(outcome, ReadFailed)
    assert outcome.reason == "FILL_TS_OUT_OF_WINDOW"


def test_list_fills_fail_closed_when_window_cannot_split_and_full():
    rows = [{"tradeId": str(i), "ts": 1000} for i in range(100)]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})

    outcome = _client(handler).list_fills(
        "BTC-USDT-SWAP", begin_ms=1000, end_ms=1000
    )
    assert isinstance(outcome, ReadFailed)
    assert outcome.reason == "PAGINATION_INCOMPLETE"


def test_list_history_uses_after_cursor_and_dedupes():
    orders = [
        {
            "ordId": str(i),
            "clOrdId": f"C{i}",
            "state": "filled",
            "instId": "BTC-USDT-SWAP",
        }
        for i in range(1, 251)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        after = request.url.params.get("after")
        limit = int(request.url.params["limit"])
        rows = [
            row
            for row in orders
            if after is None or int(row["ordId"]) < int(after)
        ]
        rows.sort(key=lambda row: int(row["ordId"]), reverse=True)
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows[:limit]})

    client = _client(handler)
    outcome = client.list_history("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadResult)
    assert len(outcome.data) == 250
    ids = [row["ordId"] for row in outcome.data]
    assert len(set(ids)) == 250
    assert set(ids) == {str(i) for i in range(1, 251)}


def test_list_history_fail_closed_when_cursor_returns_no_new_ord_id():
    rows = [
        {"ordId": str(i), "clOrdId": f"C{i}", "state": "filled"}
        for i in range(100, 0, -1)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})

    outcome = _client(handler).list_history("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadFailed)
    assert outcome.reason == "PAGINATION_INCOMPLETE"


def test_page_primitives_return_rows_full_flags_and_history_cursor():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append((request.url.path, params))
        if request.url.path == "/deepcoin/trade/v2/orders-pending":
            index = int(params["index"])
            rows = (
                [{"ordId": str(i)} for i in range(100)]
                if index == 1
                else [{"ordId": "100"}]
            )
            return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})
        if request.url.path == "/deepcoin/trade/fills":
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "msg": "",
                    "data": [{"tradeId": "t1", "ts": 1500}],
                },
            )
        if request.url.path == "/deepcoin/trade/orders-history":
            if "after" not in params:
                rows = [{"ordId": str(i)} for i in range(250, 150, -1)]
            else:
                rows = [{"ordId": "150"}]
            return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})
        raise AssertionError(request.url.path)

    client = _client(handler)
    first = client.pending_page("BTC-USDT-SWAP", 1)
    assert isinstance(first, deepcoin.PageResult)
    assert first.full is True
    assert len(first.rows) == 100
    second = client.pending_page("BTC-USDT-SWAP", 2)
    assert isinstance(second, deepcoin.PageResult)
    assert second.full is False
    assert second.rows == [{"ordId": "100"}]

    fills_page = client.fills_window_page("BTC-USDT-SWAP", "55", 1000, 2000)
    assert isinstance(fills_page, deepcoin.PageResult)
    assert fills_page.full is False
    assert fills_page.rows == [{"tradeId": "t1", "ts": 1500}]

    history = client.history_page("BTC-USDT-SWAP", None)
    assert isinstance(history, deepcoin.HistoryPage)
    assert history.full is True
    assert history.last_ord_id == "151"
    history2 = client.history_page("BTC-USDT-SWAP", history.last_ord_id)
    assert isinstance(history2, deepcoin.HistoryPage)
    assert history2.full is False
    assert history2.last_ord_id == "150"

    assert seen[0] == (
        "/deepcoin/trade/v2/orders-pending",
        {"index": "1", "instId": "BTC-USDT-SWAP", "limit": "100"},
    )
    assert seen[1] == (
        "/deepcoin/trade/v2/orders-pending",
        {"index": "2", "instId": "BTC-USDT-SWAP", "limit": "100"},
    )
    assert seen[2][1] == {
        "begin": "1000",
        "end": "2000",
        "instId": "BTC-USDT-SWAP",
        "instType": "SWAP",
        "limit": "100",
        "ordId": "55",
    }
    assert seen[3][1] == {
        "instId": "BTC-USDT-SWAP",
        "instType": "SWAP",
        "limit": "100",
    }
    assert seen[4][1] == {
        "after": "151",
        "instId": "BTC-USDT-SWAP",
        "instType": "SWAP",
        "limit": "100",
    }


def test_page_primitives_preserve_read_failed_reasons_and_full_fills_page():
    def invalid_pending(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": "0", "msg": "", "data": {"x": 1}})

    outcome = _client(invalid_pending).pending_page("BTC-USDT-SWAP", 1)
    assert isinstance(outcome, ReadFailed)
    assert outcome.reason == "INVALID_DATA"

    def out_of_window(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": "0", "msg": "", "data": [{"tradeId": "t1", "ts": 500}]},
        )

    outcome = _client(out_of_window).fills_window_page(
        "BTC-USDT-SWAP", None, 1000, 2000
    )
    assert isinstance(outcome, ReadFailed)
    assert outcome.reason == "FILL_TS_OUT_OF_WINDOW"

    def missing_ord(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"code": "0", "msg": "", "data": [{"clOrdId": "x"}]}
        )

    outcome = _client(missing_ord).history_page("BTC-USDT-SWAP")
    assert isinstance(outcome, ReadFailed)
    assert outcome.reason == "MISSING_ORD_ID"

    def full_fills(request: httpx.Request) -> httpx.Response:
        rows = [{"tradeId": str(i), "ts": 1500} for i in range(100)]
        return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})

    page = _client(full_fills).fills_window_page(
        "BTC-USDT-SWAP", None, 1000, 2000
    )
    assert isinstance(page, deepcoin.PageResult)
    assert page.full is True
    assert len(page.rows) == 100


def test_cancel_order_classification_and_payload():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(
            200,
            json={"code": "0", "msg": "", "data": {"ordId": "55", "sCode": "0", "sMsg": ""}},
        )

    result = _client(handler).cancel_order("BTC-USDT-SWAP", "55")
    assert isinstance(result, Accepted)
    assert result.venue_order_id == "55"
    assert captured["body"] == '{"instId":"BTC-USDT-SWAP","ordId":"55"}'


def test_throttle_enforces_min_interval_per_endpoint(monkeypatch):
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 1.1)
    deepcoin.reset_throttle()
    clock = {"now": 100.0}
    sleeps = []

    def fake_monotonic():
        return clock["now"]

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(deepcoin, "_monotonic", fake_monotonic)
    monkeypatch.setattr(deepcoin, "_sleep", fake_sleep)
    deepcoin._throttle("/a")
    assert sleeps == []
    clock["now"] = 100.2
    deepcoin._throttle("/a")
    assert sleeps == [pytest.approx(0.9)]
    clock["now"] = 102.3
    deepcoin._throttle("/a")
    assert len(sleeps) == 1
    deepcoin._throttle("/b")
    assert len(sleeps) == 1


def test_logs_never_contain_credentials_headers_or_signature(caplog):
    captured_headers = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "code": "0",
                "msg": "",
                "data": {"ordId": "9001", "clOrdId": "TP000000001000000001", "sCode": "0"},
            },
        )

    caplog.set_level(logging.DEBUG)
    payload = deepcoin.build_order_payload(
        market_instrument_id="BINANCE:SWAP:BTC-USDT",
        direction="LONG",
        position_effect="OPEN",
        order_type="MARKET",
        contracts=1,
        cl_ord_id="TP000000001000000001",
    )
    _client(handler).place_order(payload)
    text = caplog.text
    assert "r20-test-key" not in text
    assert SECRET not in text
    assert "r20-test-passphrase" not in text
    assert captured_headers["dc-access-sign"] not in text
    assert "DC-ACCESS-" not in text
