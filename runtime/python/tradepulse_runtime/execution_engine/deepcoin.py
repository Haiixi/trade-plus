"""Deepcoin USDT 永续 REST 适配器（签名、限频、结果分类与下单载荷）。

第 20 轮（AC-6）：Python 执行器只负责「按已核实的官方口径」把订单送到
Deepcoin 永续，并把回执分成可判定的三类（Accepted / Rejected / Unknown）。
读请求分成 ReadResult / ReadFailed。所有数量、价格与手续费都用 Decimal
精确运算，不猜未核实的参数组合（例如平仓不带 reduceOnly）。

日志只记录方法、路径、订单号与结果分类，不输出请求头、签名原文、
密钥或 Passphrase。

第 28 轮（R28-2）：新增保护性触发单（trigger order）适配。触发单字段依据
CCXT 源码 ``js/src/deepcoin.js``（提交 ``e6fea731``，2026-12-15）推断；真实触发单
行为、clOrdId 是否被接受/回显、触发后成交查询均未在真实环境验证（AC-7 真实环境
验证前不视为已验证）。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_FLOOR, ROUND_UP, localcontext
from typing import Any, Mapping
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.deepcoin.com"
BASE_URL_ENV_VAR = "TRADEPULSE_DEEPCOIN_BASE_URL"

# 每个端点两次调用间隔下限（官方多数接口 1 次/秒）。
MIN_INTERVAL_SEC = 1.1

# 行情标的（Binance 永续）到 Deepcoin 永续 instId 的显式映射。
# 与 Java RealExecutionAdmissionService 中的表保持一致（测试里有相同字面量互证）。
INSTRUMENT_MAP = {
    "BINANCE:SWAP:BTC-USDT": "BTC-USDT-SWAP",
    "BINANCE:SWAP:ETH-USDT": "ETH-USDT-SWAP",
}

# (direction, position_effect) -> (side, posSide)，全部 tdMode=cross / mrgPosition=merge。
# 四个固定组合与官方下单示例逐字段一致，不带 reduceOnly。
ORDER_COMBO_MAP = {
    ("LONG", "OPEN"): ("buy", "long"),
    ("LONG", "CLOSE"): ("sell", "long"),
    ("SHORT", "OPEN"): ("sell", "short"),
    ("SHORT", "CLOSE"): ("buy", "short"),
}

ORDER_TYPE_MAP = {"MARKET": "market", "LIMIT": "limit"}

# 交易所客户单号格式：TP + base36(ts,9) + base36(orderId,9)，总长 20。
CLIENT_ORDER_ID_RE = re.compile(r"^TP[A-Z0-9]{18}$")
# 保护触发单客户单号：TPP + base36(protectionId,7) + S/T + base36(attemptNo,3)，共 14。
TRIGGER_CLIENT_ORDER_ID_RE = re.compile(r"^[A-Z0-9]{6,20}$")
# 明确拒绝的业务码中，仅「持仓/余额暂不足」可随后续入账变化而重试（CCXT :358-370）。
TRIGGER_RETRYABLE_CODES = frozenset({"31", "36"})

_QUERY_VALUE_RE = re.compile(r"^[A-Za-z0-9._~-]*$")
_ISO_MS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

_ORDER_PATH = "/deepcoin/trade/order"
_ORDER_BY_ID_PATH = "/deepcoin/trade/orderByID"
_FINISH_ORDER_BY_ID_PATH = "/deepcoin/trade/finishOrderByID"
_PENDING_PATH = "/deepcoin/trade/v2/orders-pending"
_FILLS_PATH = "/deepcoin/trade/fills"
_HISTORY_PATH = "/deepcoin/trade/orders-history"
_CANCEL_PATH = "/deepcoin/trade/cancel-order"
_BALANCES_PATH = "/deepcoin/account/balances"
_POSITIONS_PATH = "/deepcoin/account/positions"
# 第 28 轮（R28-2）：触发单路径（CCXT e6fea731 推断；真实环境未验证）。
_TRIGGER_ORDER_PATH = "/deepcoin/trade/trigger-order"
_TRIGGER_PENDING_PATH = "/deepcoin/trade/trigger-orders-pending"
_TRIGGER_HISTORY_PATH = "/deepcoin/trade/trigger-orders-history"
_CANCEL_TRIGGER_PATH = "/deepcoin/trade/cancel-trigger-order"

PAGE_LIMIT = 100
MAX_PENDING_PAGES = 1000
MAX_HISTORY_PAGES = 1000
MAX_FILL_ROWS = 100000


class UnsupportedOrderCombo(ValueError):
    """方向/开平/订单类型等组合不在已核实范围内（或品种未映射）。"""

    def __init__(self, code: str, detail: str | None = None):
        self.code = code
        super().__init__(detail or code)


class InstrumentNotMapped(UnsupportedOrderCombo):
    """行情标的没有对应的 Deepcoin 永续 instId。"""

    def __init__(self, instrument_id: str):
        super().__init__("INSTRUMENT_NOT_MAPPED", f"INSTRUMENT_NOT_MAPPED: {instrument_id}")


class UnsupportedQueryValue(ValueError):
    """查询参数值含不允许转义的字符。"""

    code = "UNSUPPORTED_QUERY_VALUE"

    def __init__(self, name: str, value: Any):
        super().__init__(f"UNSUPPORTED_QUERY_VALUE: {name}={value!r}")


class OrderSizeError(ValueError):
    """张数换算或合约规格校验失败（带稳定原因码）。"""

    def __init__(self, code: str, detail: str | None = None):
        self.code = code
        super().__init__(detail or code)


@dataclass(frozen=True)
class DeepcoinCredentials:
    """一次性凭据容器；禁止 repr/str 泄露密钥与 Passphrase。"""

    api_key: str
    api_secret: str = field(repr=False)
    passphrase: str = field(repr=False)

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "DeepcoinCredentials(***)"

    def __str__(self) -> str:  # pragma: no cover - trivial
        return "DeepcoinCredentials(***)"


@dataclass(frozen=True)
class Accepted:
    venue_order_id: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Rejected:
    code: str
    msg: str
    http_status: int = 0


@dataclass(frozen=True)
class Unknown:
    reason: str


PlaceResult = Accepted | Rejected | Unknown


@dataclass(frozen=True)
class ReadResult:
    data: Any


@dataclass(frozen=True)
class ReadFailed:
    reason: str


ReadOutcome = ReadResult | ReadFailed


@dataclass(frozen=True)
class PageResult:
    """单页只读结果：``rows`` 为本页行，``full`` 表示本页已满（可能还有下一页）。"""

    rows: list[Any]
    full: bool


@dataclass(frozen=True)
class HistoryPage:
    """历史订单单页：``last_ord_id`` 为下一页 ``after`` 游标（空页为 None）。"""

    rows: list[dict[str, Any]]
    full: bool
    last_ord_id: str | None = None


@dataclass(frozen=True)
class InstrumentSpec:
    ct_val: Decimal
    ct_val_ccy: str
    lot_sz: Decimal
    min_sz: Decimal
    tick_sz: Decimal
    max_mkt_sz: Decimal
    max_lmt_sz: Decimal
    lever: Decimal | None
    state: str
    quote_ccy: str
    ct_type: str


def base_url_from_env() -> str:
    raw = os.environ.get(BASE_URL_ENV_VAR, "").strip()
    return (raw or DEFAULT_BASE_URL).rstrip("/")


def iso_timestamp(dt: datetime | None = None) -> str:
    """ISO8601 毫秒 UTC：``yyyy-MM-dd'T'HH:mm:ss.SSS'Z'``。"""
    moment = dt or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    millis = moment.microsecond // 1000
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{millis:03d}Z"


def sign(secret: str, timestamp: str, method: str, request_path: str, raw_body: str = "") -> str:
    """Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + rawBody))。"""
    prehash = f"{timestamp}{str(method).upper()}{request_path}{raw_body or ''}"
    digest = hmac.new(
        str(secret).encode("utf-8"),
        prehash.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def canonical_query(params: Mapping[str, Any] | None) -> str:
    """查询串口径：参数名按字节序升序、k=v 用 & 连接、值不转义。

    值只允许 ``^[A-Za-z0-9._~-]*$``，否则拒绝（UNSUPPORTED_QUERY_VALUE）。
    """
    if not params:
        return ""
    pairs: list[tuple[bytes, str, str]] = []
    for name, value in params.items():
        key = str(name)
        if value is None:
            raise UnsupportedQueryValue(key, value)
        text = str(value)
        if not _QUERY_VALUE_RE.fullmatch(text):
            raise UnsupportedQueryValue(key, value)
        pairs.append((key.encode("utf-8"), key, text))
    pairs.sort(key=lambda item: item[0])
    return "&".join(f"{key}={text}" for _, key, text in pairs)


def decimal_string(value: Any) -> str:
    """无多余小数的十进制字符串（不用科学计数法）。"""
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as ex:
        raise ValueError(f"invalid decimal: {value!r}") from ex
    if not dec.is_finite():
        raise ValueError(f"invalid decimal: {value!r}")
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def _dec(value: Any, *, code: str = "INSTRUMENT_SPEC_INVALID") -> Decimal:
    if isinstance(value, bool) or value is None:
        raise OrderSizeError(code)
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError) as ex:
        raise OrderSizeError(code) from ex
    if not dec.is_finite():
        raise OrderSizeError(code)
    return dec


def parse_instrument_spec(spec: Mapping[str, Any] | None) -> InstrumentSpec:
    """解析并校验规格快照；缺失/非正数/非 live/非 USDT/非 linear 一律拒绝。"""
    if not isinstance(spec, Mapping):
        raise OrderSizeError("INSTRUMENT_SPEC_INVALID")
    ct_val = _dec(spec.get("ctVal"))
    lot_sz = _dec(spec.get("lotSz"))
    min_sz = _dec(spec.get("minSz"))
    tick_sz = _dec(spec.get("tickSz"))
    max_mkt_sz = _dec(spec.get("maxMktSz"))
    max_lmt_sz = _dec(spec.get("maxLmtSz"))
    for value in (ct_val, lot_sz, min_sz, tick_sz, max_mkt_sz, max_lmt_sz):
        if value <= 0:
            raise OrderSizeError("INSTRUMENT_SPEC_INVALID")
    if str(spec.get("state") or "").lower() != "live":
        raise OrderSizeError("INSTRUMENT_SPEC_INVALID")
    if str(spec.get("quoteCcy") or "") != "USDT":
        raise OrderSizeError("INSTRUMENT_SPEC_INVALID")
    ct_type = str(spec.get("ctType") or "")
    if ct_type and ct_type.lower() != "linear":
        raise OrderSizeError("INSTRUMENT_SPEC_INVALID")
    lever_raw = spec.get("lever")
    lever: Decimal | None = None
    if lever_raw is not None and str(lever_raw) != "":
        lever = _dec(lever_raw)
        if lever <= 0:
            raise OrderSizeError("INSTRUMENT_SPEC_INVALID")
    return InstrumentSpec(
        ct_val=ct_val,
        ct_val_ccy=str(spec.get("ctValCcy") or ""),
        lot_sz=lot_sz,
        min_sz=min_sz,
        tick_sz=tick_sz,
        max_mkt_sz=max_mkt_sz,
        max_lmt_sz=max_lmt_sz,
        lever=lever,
        state="live",
        quote_ccy="USDT",
        ct_type=ct_type or "linear",
    )


def contracts_from_base_qty(
    base_qty: Any,
    ct_val: Any,
    lot_sz: Any,
    min_sz: Any,
    max_sz: Any,
) -> Decimal:
    """基础币数量 -> 张数：``floor(baseQty / ctVal / lotSz) * lotSz``。

    禁止四舍五入；小于 minSz -> SIZE_BELOW_MIN，大于 maxSz -> SIZE_ABOVE_MAX，
    规格缺失/非正数 -> INSTRUMENT_SPEC_INVALID。返回整数张数（Decimal）。
    """
    ct = _dec(ct_val)
    lot = _dec(lot_sz)
    minimum = _dec(min_sz)
    maximum = _dec(max_sz)
    if ct <= 0 or lot <= 0 or minimum <= 0 or maximum <= 0:
        raise OrderSizeError("INSTRUMENT_SPEC_INVALID")
    try:
        base = _dec(base_qty)
    except OrderSizeError as ex:
        raise OrderSizeError("INSTRUMENT_SPEC_INVALID") from ex
    if base < 0:
        raise OrderSizeError("SIZE_BELOW_MIN")
    with localcontext() as ctx:
        ctx.prec = 60
        raw_lots = base / ct / lot
        lots = raw_lots.to_integral_value(rounding=ROUND_FLOOR)
        contracts = lots * lot
    if contracts != contracts.to_integral_value():
        # sz 必须按整数张发送；lotSz 非整数导致无法表达时 fail-closed。
        raise OrderSizeError("INSTRUMENT_SPEC_INVALID", "non-integer contracts")
    if contracts < minimum:
        raise OrderSizeError("SIZE_BELOW_MIN")
    if contracts > maximum:
        raise OrderSizeError("SIZE_ABOVE_MAX")
    return contracts


def round_price(px: Any, tick_sz: Any, direction: str) -> Decimal:
    """限价按 tickSz 取整：买入向下、卖出向上（不改善价格）；px<=0 拒绝。"""
    try:
        price = Decimal(str(px))
        tick = Decimal(str(tick_sz))
    except (InvalidOperation, ValueError) as ex:
        raise ValueError("PRICE_MUST_BE_POSITIVE") from ex
    if not price.is_finite() or price <= 0:
        raise ValueError("PRICE_MUST_BE_POSITIVE")
    if not tick.is_finite() or tick <= 0:
        raise ValueError("INVALID_TICK_SIZE")
    side = str(direction or "").strip().lower()
    if side == "buy":
        rounding = ROUND_DOWN
    elif side == "sell":
        rounding = ROUND_UP
    else:
        raise UnsupportedOrderCombo("ORDER_COMBO_UNSUPPORTED", f"unsupported side: {direction}")
    with localcontext() as ctx:
        ctx.prec = 60
        ticks = (price / tick).to_integral_value(rounding=rounding)
        rounded = ticks * tick
    if rounded <= 0:
        raise ValueError("PRICE_MUST_BE_POSITIVE")
    return rounded


def resolve_inst_id(market_instrument_id: str, inst_id: str | None = None) -> str:
    mapped = INSTRUMENT_MAP.get(str(market_instrument_id))
    if mapped is None and str(market_instrument_id) in INSTRUMENT_MAP.values():
        mapped = str(market_instrument_id)
    if mapped is None:
        raise InstrumentNotMapped(str(market_instrument_id))
    if inst_id is not None and str(inst_id) != mapped:
        raise InstrumentNotMapped(str(market_instrument_id))
    return mapped


def build_order_payload(
    market_instrument_id: str | None = None,
    direction: str | None = None,
    position_effect: str | None = None,
    order_type: str | None = None,
    contracts: Any = None,
    cl_ord_id: str | None = None,
    limit_price: Any = None,
    *,
    inst_id: str | None = None,
) -> dict[str, Any]:
    """构造 Deepcoin 永续下单请求体（固定字段，无 reduceOnly/ccy/tgtCcy/tag）。"""
    if not market_instrument_id and inst_id:
        market_instrument_id = inst_id
    resolved_inst = resolve_inst_id(str(market_instrument_id or ""), inst_id)
    dir_u = str(direction or "").strip().upper()
    effect_u = str(position_effect or "").strip().upper()
    combo = ORDER_COMBO_MAP.get((dir_u, effect_u))
    if combo is None:
        raise UnsupportedOrderCombo(
            "ORDER_COMBO_UNSUPPORTED", f"unsupported combo: {direction}/{position_effect}"
        )
    side, pos_side = combo

    type_u = str(order_type or "").strip().upper()
    ord_type = ORDER_TYPE_MAP.get(type_u)
    if ord_type is None:
        raise UnsupportedOrderCombo("ORDER_COMBO_UNSUPPORTED", f"unsupported order type: {order_type}")

    try:
        sz_dec = Decimal(str(contracts))
    except (InvalidOperation, ValueError) as ex:
        raise ValueError("invalid contracts") from ex
    if not sz_dec.is_finite() or sz_dec <= 0 or sz_dec != sz_dec.to_integral_value():
        raise ValueError("contracts must be a positive integer")

    if not cl_ord_id or not str(cl_ord_id).strip():
        raise ValueError("clOrdId is required")
    cl_text = str(cl_ord_id).strip()

    payload: dict[str, Any] = {
        "instId": resolved_inst,
        "tdMode": "cross",
        "side": side,
        "posSide": pos_side,
        "mrgPosition": "merge",
        "ordType": ord_type,
        "sz": decimal_string(sz_dec),
        "clOrdId": cl_text,
    }
    if type_u == "LIMIT":
        if limit_price is None:
            raise ValueError("PRICE_MISSING")
        payload["px"] = decimal_string(limit_price)
    return payload


def validate_trigger_client_order_id(value: Any) -> bool:
    """触发单客户单号格式：6-20 位大写字母或数字。"""
    return isinstance(value, str) and bool(TRIGGER_CLIENT_ORDER_ID_RE.fullmatch(value))


def build_trigger_order_payload(
    inst_id: str,
    side: str,
    pos_side: str,
    contracts: Any,
    trigger_price: Any,
    *,
    client_order_id: str,
    tick_sz: Any,
) -> dict[str, Any]:
    """构造保护触发单请求体（触发单字段为 CCXT 字段 + clOrdId；真实交易所是否接受未验证）。

    请求体字段：instId/productGroup/sz/side/orderType/triggerPrice/isCrossMargin/
    tdMode/posSide/mrgPosition/clOrdId（真实交易所是否接受 clOrdId 未验证）；
    不发送 instType/triggerPxType/price。
    ``triggerPrice`` 按 ``round_price`` 以 tick 取整：买入(tick)向下、卖出(tick)向上——
    与既有 round_price 方向约定一致（多头平仓 sell 向上、空头平仓 buy 向下）。
    """
    resolved_inst = str(inst_id or "").strip()
    if not resolved_inst:
        raise ValueError("instId is required")
    side_l = str(side or "").strip().lower()
    pos_l = str(pos_side or "").strip().lower()
    if side_l not in ("buy", "sell") or pos_l not in ("long", "short"):
        raise UnsupportedOrderCombo(
            "ORDER_COMBO_UNSUPPORTED",
            f"unsupported trigger combo: {side}/{pos_side}",
        )
    try:
        sz_dec = Decimal(str(contracts))
    except (InvalidOperation, ValueError) as ex:
        raise ValueError("invalid contracts") from ex
    if not sz_dec.is_finite() or sz_dec <= 0 or sz_dec != sz_dec.to_integral_value():
        raise ValueError("contracts must be a positive integer")
    cl_text = str(client_order_id or "").strip()
    if not validate_trigger_client_order_id(cl_text):
        raise ValueError("INVALID_TRIGGER_CLIENT_ORDER_ID")
    rounded = round_price(trigger_price, tick_sz, side_l)
    return {
        "instId": resolved_inst,
        "productGroup": "Swap",
        "sz": decimal_string(sz_dec),
        "side": side_l,
        "orderType": "market",
        "triggerPrice": decimal_string(rounded),
        "isCrossMargin": 1,
        "tdMode": "cross",
        "posSide": pos_l,
        "mrgPosition": "merge",
        "clOrdId": cl_text,
    }


def trigger_hit(
    side: str,
    pos_side: str,
    trigger_price: Any,
    last: Any,
    *,
    leg_type: str | None = None,
) -> bool:
    """判断触发条件是否命中。

    第 2 节规则（按持仓方向区分止损/止盈）：
    - LONG：止损 ``last <= trigger`` 触发、止盈 ``last >= trigger`` 触发；
    - SHORT：止损 ``last >= trigger`` 触发、止盈 ``last <= trigger`` 触发。

    四参数调用（不传 ``leg_type``）按触发单方向规则：``sell`` 在
    ``last <= trigger`` 触发（平多止损），``buy`` 在 ``last >= trigger`` 触发
    （平空止损）。替身/执行器从代次单号或腿类型显式传 ``leg_type`` 以覆盖
    止盈方向。
    """
    side_l = str(side or "").strip().lower()
    pos_l = str(pos_side or "").strip().lower()
    if side_l not in ("buy", "sell") or pos_l not in ("long", "short"):
        raise UnsupportedOrderCombo(
            "ORDER_COMBO_UNSUPPORTED",
            f"unsupported trigger combo: {side}/{pos_side}",
        )
    try:
        trigger = Decimal(str(trigger_price))
        price = Decimal(str(last))
    except (InvalidOperation, ValueError) as ex:
        raise ValueError("invalid trigger price") from ex
    if not trigger.is_finite() or not price.is_finite():
        raise ValueError("invalid trigger price")
    if leg_type is not None:
        kind = str(leg_type).strip().upper()
        direction_long = pos_l == "long"
        if kind in ("STOP_LOSS", "SL"):
            return price <= trigger if direction_long else price >= trigger
        if kind in ("TAKE_PROFIT", "TP"):
            return price >= trigger if direction_long else price <= trigger
        raise ValueError(f"invalid leg_type: {leg_type}")
    if side_l == "sell":
        return price <= trigger
    return price >= trigger


def classify_rejection(code: Any) -> bool:
    """触发单明确拒绝码中是否可重试：仅 31（持仓不足）/ 36（余额不足）可重试。"""
    if code is None:
        return False
    return str(code).strip() in TRIGGER_RETRYABLE_CODES


# ---------------------------------------------------------------------------
# 进程内限频（每个端点两次调用间隔 >= MIN_INTERVAL_SEC）
# ---------------------------------------------------------------------------

_throttle_lock = threading.Lock()
_last_called: dict[str, float] = {}


def reset_throttle() -> None:
    """清空限频状态（测试用）。"""
    with _throttle_lock:
        _last_called.clear()


def _monotonic() -> float:
    return time.monotonic()


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _throttle(endpoint: str) -> None:
    interval = float(MIN_INTERVAL_SEC)
    if interval <= 0:
        return
    with _throttle_lock:
        now = _monotonic()
        last = _last_called.get(endpoint)
        wait = 0.0 if last is None else interval - (now - last)
        if wait > 0:
            _sleep(wait)
            now = now + wait
        _last_called[endpoint] = now


@dataclass(frozen=True)
class _RawResponse:
    status: int | None
    payload: dict[str, Any] | None
    error: str | None


def _parse_json_object(response: httpx.Response) -> tuple[dict[str, Any] | None, str | None]:
    try:
        payload = response.json()
    except ValueError:
        return None, "INVALID_JSON"
    if not isinstance(payload, dict):
        return None, "NOT_OBJECT"
    return payload, None


class DeepcoinClient:
    """Deepcoin REST 客户端。写请求返回 PlaceResult，读请求返回 ReadOutcome。

    触发单方法（R28-2）字段依据 CCXT 源码 e6fea731 推断；真实触发单行为、
    clOrdId 是否被接受/回显、触发后成交查询均未在真实环境验证。
    """

    def __init__(
        self,
        client: httpx.Client | None = None,
        base_url: str | None = None,
        creds: DeepcoinCredentials | None = None,
        *,
        timeout: float = 5.0,
    ):
        self._client = client
        self._owns_client = client is None
        self._timeout = timeout
        self.base_url = (base_url or base_url_from_env()).rstrip("/")
        self._creds = creds

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self._timeout)
            self._owns_client = True
        return self._client

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        auth: bool = True,
    ) -> _RawResponse:
        method_u = method.upper()
        try:
            query = canonical_query(params)
        except UnsupportedQueryValue as ex:
            return _RawResponse(None, None, str(ex))
        request_path = f"{path}?{query}" if query else path
        raw_body = ""
        headers: dict[str, str] = {}
        if method_u != "GET":
            raw_body = json.dumps(
                payload or {}, separators=(",", ":"), sort_keys=True, ensure_ascii=False
            )
        if auth:
            creds = self._creds
            if creds is None:
                return _RawResponse(None, None, "MISSING_CREDENTIALS")
            timestamp = iso_timestamp()
            headers = {
                "DC-ACCESS-KEY": creds.api_key,
                "DC-ACCESS-SIGN": sign(
                    creds.api_secret, timestamp, method_u, request_path, raw_body
                ),
                "DC-ACCESS-TIMESTAMP": timestamp,
                "DC-ACCESS-PASSPHRASE": creds.passphrase,
            }
            if method_u != "GET":
                headers["Content-Type"] = "application/json"

        _throttle(path)
        url = f"{self.base_url}{request_path}"
        try:
            response = self._http().request(
                method_u,
                url,
                headers=headers,
                content=raw_body.encode("utf-8") if method_u != "GET" else None,
            )
        except httpx.TimeoutException:
            return _RawResponse(None, None, "TIMEOUT")
        except httpx.HTTPError:
            return _RawResponse(None, None, "TRANSPORT_ERROR")
        status = int(response.status_code)
        parsed, parse_error = _parse_json_object(response)
        return _RawResponse(status, parsed, parse_error)

    @staticmethod
    def _classify_write(raw: _RawResponse) -> PlaceResult:
        if raw.status is None:
            return Unknown(raw.error or "TRANSPORT_ERROR")
        if raw.status >= 500:
            return Unknown(f"HTTP_{raw.status}")
        if raw.error or raw.payload is None:
            return Unknown(raw.error or "INVALID_JSON")
        payload = raw.payload
        code_raw = payload.get("code")
        if code_raw is None:
            return Unknown("MISSING_CODE")
        code = str(code_raw)
        msg = str(payload.get("msg") or "")
        if code != "0":
            return Rejected(code, msg, raw.status)
        data = payload.get("data")
        if not isinstance(data, dict):
            return Unknown("MISSING_DATA")
        s_code = data.get("sCode")
        if s_code is None:
            return Unknown("MISSING_SCODE")
        if str(s_code) != "0":
            return Rejected(str(s_code), str(data.get("sMsg") or ""), raw.status)
        ord_id = data.get("ordId")
        if ord_id is None or str(ord_id) == "":
            return Unknown("MISSING_ORD_ID")
        return Accepted(str(ord_id), payload)

    @staticmethod
    def _classify_read(raw: _RawResponse) -> ReadOutcome:
        if raw.status is None:
            return ReadFailed(raw.error or "TRANSPORT_ERROR")
        if raw.status >= 500:
            return ReadFailed(f"HTTP_{raw.status}")
        if raw.error or raw.payload is None:
            return ReadFailed(raw.error or "INVALID_JSON")
        payload = raw.payload
        code_raw = payload.get("code")
        if code_raw is None:
            return ReadFailed("MISSING_CODE")
        code = str(code_raw)
        if code != "0":
            return ReadFailed(f"CODE:{code}:{payload.get('msg') or ''}")
        if "data" not in payload:
            return ReadFailed("MISSING_DATA")
        return ReadResult(payload.get("data"))

    def place_order(self, payload: dict[str, Any]) -> PlaceResult:
        cl_ord_id = payload.get("clOrdId") if isinstance(payload, dict) else None
        raw = self._request("POST", _ORDER_PATH, payload=payload)
        result = self._classify_write(raw)
        logger.info(
            "deepcoin POST path=%s clOrdId=%s outcome=%s%s",
            _ORDER_PATH,
            cl_ord_id,
            result.__class__.__name__,
            f" reason={result.reason}"
            if isinstance(result, Unknown)
            else f" code={result.code}"
            if isinstance(result, Rejected)
            else f" ordId={result.venue_order_id}",
        )
        return result

    def get_order(self, inst_id: str, ord_id: str) -> ReadOutcome:
        params = {"instId": str(inst_id), "ordId": str(ord_id)}
        first = self._classify_read(self._request("GET", _ORDER_BY_ID_PATH, params=params))
        if isinstance(first, ReadFailed):
            logger.info(
                "deepcoin read path=%s instId=%s ordId=%s outcome=ReadFailed",
                _ORDER_BY_ID_PATH,
                inst_id,
                ord_id,
            )
            return first
        data = first.data
        found = False
        if isinstance(data, list):
            found = len(data) > 0
        elif isinstance(data, dict):
            found = bool(data)
        if found:
            logger.info(
                "deepcoin read path=%s instId=%s ordId=%s outcome=ReadResult",
                _ORDER_BY_ID_PATH,
                inst_id,
                ord_id,
            )
            return first
        second = self._classify_read(
            self._request("GET", _FINISH_ORDER_BY_ID_PATH, params=params)
        )
        logger.info(
            "deepcoin read path=%s instId=%s ordId=%s outcome=%s",
            _FINISH_ORDER_BY_ID_PATH,
            inst_id,
            ord_id,
            second.__class__.__name__,
        )
        return second

    def get_balances(self) -> ReadOutcome:
        params = {"ccy": "USDT", "instType": "SWAP"}
        result = self._classify_read(self._request("GET", _BALANCES_PATH, params=params))
        logger.info(
            "deepcoin read path=%s outcome=%s",
            _BALANCES_PATH,
            result.__class__.__name__,
        )
        return result

    def get_positions(self, inst_id: str | None = None) -> ReadOutcome:
        params: dict[str, Any] = {"instType": "SWAP"}
        if inst_id is not None and str(inst_id) != "":
            params["instId"] = str(inst_id)
        result = self._classify_read(
            self._request("GET", _POSITIONS_PATH, params=params)
        )
        logger.info(
            "deepcoin read path=%s instId=%s outcome=%s",
            _POSITIONS_PATH,
            inst_id,
            result.__class__.__name__,
        )
        return result

    def pending_page(
        self, inst_id: str | None = None, index: int = 1
    ) -> PageResult | ReadFailed:
        """未成交订单单页原语：``index`` 从 1 开始，页满表示可能还有下一页。"""
        params: dict[str, Any] = {"index": int(index), "limit": PAGE_LIMIT}
        if inst_id is not None and str(inst_id) != "":
            params["instId"] = str(inst_id)
        outcome = self._classify_read(
            self._request("GET", _PENDING_PATH, params=params)
        )
        if isinstance(outcome, ReadFailed):
            logger.info(
                "deepcoin read path=%s instId=%s outcome=ReadFailed",
                _PENDING_PATH,
                inst_id,
            )
            return outcome
        data = outcome.data
        if data is None:
            data = []
        if not isinstance(data, list):
            logger.info(
                "deepcoin read path=%s instId=%s outcome=ReadFailed",
                _PENDING_PATH,
                inst_id,
            )
            return ReadFailed("INVALID_DATA")
        return PageResult(rows=list(data), full=len(data) >= PAGE_LIMIT)

    def list_pending(self, inst_id: str | None = None) -> ReadOutcome:
        """未成交订单完整分页：index 从 1、limit=100，页长 <100 或空页结束。"""
        all_rows: list[Any] = []
        for index in range(1, MAX_PENDING_PAGES + 1):
            page = self.pending_page(inst_id, index)
            if isinstance(page, ReadFailed):
                return page
            all_rows.extend(page.rows)
            if not page.full:
                logger.info(
                    "deepcoin read path=%s instId=%s outcome=ReadResult rows=%s",
                    _PENDING_PATH,
                    inst_id,
                    len(all_rows),
                )
                return ReadResult(all_rows)
        logger.info(
            "deepcoin read path=%s instId=%s outcome=ReadFailed reason=PAGINATION_INCOMPLETE",
            _PENDING_PATH,
            inst_id,
        )
        return ReadFailed("PAGINATION_INCOMPLETE")

    def fills_window_page(
        self,
        inst_id: str,
        ord_id: str | None,
        begin_ms: int,
        end_ms: int,
    ) -> PageResult | ReadFailed:
        """成交单页原语（毫秒时间窗 + 可选 ordId）：校验行结构与 ts 窗口。"""
        begin = int(begin_ms)
        end = int(end_ms)
        params: dict[str, Any] = {
            "begin": begin,
            "end": end,
            "instId": str(inst_id),
            "instType": "SWAP",
            "limit": PAGE_LIMIT,
        }
        if ord_id is not None and str(ord_id) != "":
            params["ordId"] = str(ord_id)
        outcome = self._classify_read(self._request("GET", _FILLS_PATH, params=params))
        if isinstance(outcome, ReadFailed):
            return outcome
        data = outcome.data
        if data is None:
            data = []
        if not isinstance(data, list):
            return ReadFailed("INVALID_DATA")
        rows: list[dict[str, Any]] = []
        for row in data:
            if not isinstance(row, dict):
                return ReadFailed("INVALID_DATA")
            ts_raw = row.get("ts")
            try:
                ts_val = int(str(ts_raw))
            except (TypeError, ValueError):
                return ReadFailed("FILL_TS_INVALID")
            if ts_val < begin or ts_val > end:
                return ReadFailed("FILL_TS_OUT_OF_WINDOW")
            rows.append(row)
        return PageResult(rows=rows, full=len(data) >= PAGE_LIMIT)

    def _list_fills_window(
        self,
        inst_id: str,
        ord_id: str | None,
        begin_ms: int,
        end_ms: int,
        collected: dict[str, dict[str, Any]],
        stats: dict[str, int],
    ) -> ReadFailed | None:
        page = self.fills_window_page(inst_id, ord_id, begin_ms, end_ms)
        if isinstance(page, ReadFailed):
            return page
        for row in page.rows:
            trade_id = str(row.get("tradeId") or "")
            key = trade_id or f"{begin_ms}:{end_ms}:{len(collected)}"
            if trade_id and trade_id in collected:
                continue
            collected[key] = row
            stats["rows"] += 1
            if stats["rows"] > MAX_FILL_ROWS:
                return ReadFailed("PAGINATION_INCOMPLETE")
        if not page.full:
            return None
        if begin_ms >= end_ms:
            return ReadFailed("PAGINATION_INCOMPLETE")
        mid = (begin_ms + end_ms) // 2
        failure = self._list_fills_window(
            inst_id, ord_id, begin_ms, mid, collected, stats
        )
        if failure is not None:
            return failure
        return self._list_fills_window(
            inst_id, ord_id, mid + 1, end_ms, collected, stats
        )

    def list_fills(
        self,
        inst_id: str,
        ord_id: str | None = None,
        begin_ms: int | None = None,
        end_ms: int | None = None,
    ) -> ReadOutcome:
        """成交完整拉取：按毫秒时间窗递归二分，页满则拆窗，按 tradeId 去重。"""
        begin = int(begin_ms) if begin_ms is not None else 1
        end = int(end_ms) if end_ms is not None else int(time.time() * 1000)
        if begin < 0:
            begin = 1
        if end < begin:
            return ReadResult([])
        collected: dict[str, dict[str, Any]] = {}
        stats = {"rows": 0}
        failure = self._list_fills_window(
            inst_id, ord_id, begin, end, collected, stats
        )
        if failure is not None:
            logger.info(
                "deepcoin read path=%s instId=%s ordId=%s outcome=ReadFailed reason=%s",
                _FILLS_PATH,
                inst_id,
                ord_id,
                failure.reason,
            )
            return failure
        logger.info(
            "deepcoin read path=%s instId=%s ordId=%s outcome=ReadResult rows=%s",
            _FILLS_PATH,
            inst_id,
            ord_id,
            len(collected),
        )
        return ReadResult(list(collected.values()))

    def history_page(
        self, inst_id: str, after: str | None = None
    ) -> HistoryPage | ReadFailed:
        """历史订单单页原语：``after`` 为上一页最后 ordId，按 ordId 倒序。"""
        params: dict[str, Any] = {
            "instId": str(inst_id),
            "instType": "SWAP",
            "limit": PAGE_LIMIT,
        }
        if after is not None and str(after) != "":
            params["after"] = str(after)
        outcome = self._classify_read(
            self._request("GET", _HISTORY_PATH, params=params)
        )
        if isinstance(outcome, ReadFailed):
            logger.info(
                "deepcoin read path=%s instId=%s outcome=ReadFailed",
                _HISTORY_PATH,
                inst_id,
            )
            return outcome
        data = outcome.data
        if data is None:
            data = []
        if not isinstance(data, list):
            return ReadFailed("INVALID_DATA")
        rows: list[dict[str, Any]] = []
        for row in data:
            if not isinstance(row, dict):
                return ReadFailed("INVALID_DATA")
            ord_id = str(row.get("ordId") or "")
            if not ord_id:
                return ReadFailed("MISSING_ORD_ID")
            rows.append(row)
        last_ord_id = str(rows[-1].get("ordId") or "") if rows else None
        return HistoryPage(
            rows=rows, full=len(data) >= PAGE_LIMIT, last_ord_id=last_ord_id
        )

    def list_history(self, inst_id: str) -> ReadOutcome:
        """历史订单完整分页：after=<上一页最后 ordId> 游标，按 ordId 去重。"""
        all_rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        cursor: str | None = None
        for page_no in range(1, MAX_HISTORY_PAGES + 1):
            page = self.history_page(inst_id, cursor)
            if isinstance(page, ReadFailed):
                return page
            if not page.rows:
                logger.info(
                    "deepcoin read path=%s instId=%s outcome=ReadResult rows=%s",
                    _HISTORY_PATH,
                    inst_id,
                    len(all_rows),
                )
                return ReadResult(all_rows)
            new_ids: list[str] = []
            page_ids: list[str] = []
            for row in page.rows:
                ord_id = str(row.get("ordId") or "")
                page_ids.append(ord_id)
                if ord_id in seen:
                    continue
                seen.add(ord_id)
                new_ids.append(ord_id)
                all_rows.append(row)
            if not new_ids:
                return ReadFailed("PAGINATION_INCOMPLETE")
            if not page.full:
                logger.info(
                    "deepcoin read path=%s instId=%s outcome=ReadResult rows=%s",
                    _HISTORY_PATH,
                    inst_id,
                    len(all_rows),
                )
                return ReadResult(all_rows)
            next_cursor = page_ids[-1]
            if next_cursor == cursor:
                return ReadFailed("PAGINATION_INCOMPLETE")
            cursor = next_cursor
        return ReadFailed("PAGINATION_INCOMPLETE")

    def cancel_order(self, inst_id: str, ord_id: str) -> PlaceResult:
        payload = {"instId": str(inst_id), "ordId": str(ord_id)}
        raw = self._request("POST", _CANCEL_PATH, payload=payload)
        result = self._classify_write(raw)
        logger.info(
            "deepcoin cancel result path=%s instId=%s ordId=%s outcome=%s",
            _CANCEL_PATH,
            inst_id,
            ord_id,
            result.__class__.__name__,
        )
        return result

    # -- 第 28 轮：触发单（CCXT e6fea731 推断，真实环境未验证） -------------

    def place_trigger_order(self, payload: dict[str, Any]) -> PlaceResult:
        cl_ord_id = payload.get("clOrdId") if isinstance(payload, dict) else None
        raw = self._request("POST", _TRIGGER_ORDER_PATH, payload=payload)
        result = self._classify_write(raw)
        logger.info(
            "deepcoin POST path=%s clOrdId=%s outcome=%s%s",
            _TRIGGER_ORDER_PATH,
            cl_ord_id,
            result.__class__.__name__,
            f" reason={result.reason}"
            if isinstance(result, Unknown)
            else f" code={result.code}"
            if isinstance(result, Rejected)
            else f" ordId={result.venue_order_id}",
        )
        return result

    def cancel_trigger_order(self, inst_id: str, ord_id: str) -> PlaceResult:
        payload = {"instId": str(inst_id), "ordId": str(ord_id)}
        raw = self._request("POST", _CANCEL_TRIGGER_PATH, payload=payload)
        result = self._classify_write(raw)
        logger.info(
            "deepcoin cancel-trigger result path=%s instId=%s ordId=%s outcome=%s",
            _CANCEL_TRIGGER_PATH,
            inst_id,
            ord_id,
            result.__class__.__name__,
        )
        return result

    def trigger_pending_page(
        self, inst_id: str, index: int = 1
    ) -> PageResult | ReadFailed:
        """触发挂单单页原语；``index`` 从 1 开始，页满表示可能还有下一页。"""
        params: dict[str, Any] = {
            "index": int(index),
            "instId": str(inst_id),
            "instType": "SWAP",
            "limit": PAGE_LIMIT,
        }
        outcome = self._classify_read(
            self._request("GET", _TRIGGER_PENDING_PATH, params=params)
        )
        if isinstance(outcome, ReadFailed):
            logger.info(
                "deepcoin read path=%s instId=%s outcome=ReadFailed",
                _TRIGGER_PENDING_PATH,
                inst_id,
            )
            return outcome
        data = outcome.data
        if data is None:
            data = []
        if not isinstance(data, list):
            logger.info(
                "deepcoin read path=%s instId=%s outcome=ReadFailed",
                _TRIGGER_PENDING_PATH,
                inst_id,
            )
            return ReadFailed("INVALID_DATA")
        return PageResult(rows=list(data), full=len(data) >= PAGE_LIMIT)

    def list_trigger_pending(self, inst_id: str) -> ReadOutcome:
        """触发挂单完整分页：index 从 1、limit=100，页长 <100 或空页结束。"""
        all_rows: list[Any] = []
        for index in range(1, MAX_PENDING_PAGES + 1):
            page = self.trigger_pending_page(inst_id, index)
            if isinstance(page, ReadFailed):
                return page
            all_rows.extend(page.rows)
            if not page.full:
                logger.info(
                    "deepcoin read path=%s instId=%s outcome=ReadResult rows=%s",
                    _TRIGGER_PENDING_PATH,
                    inst_id,
                    len(all_rows),
                )
                return ReadResult(all_rows)
        logger.info(
            "deepcoin read path=%s instId=%s outcome=ReadFailed reason=PAGINATION_INCOMPLETE",
            _TRIGGER_PENDING_PATH,
            inst_id,
        )
        return ReadFailed("PAGINATION_INCOMPLETE")

    def trigger_history_page(
        self, inst_id: str, after: str | None = None
    ) -> HistoryPage | ReadFailed:
        """触发单历史单页原语：``after`` 为上一页最后 ordId，按 ordId 倒序。"""
        params: dict[str, Any] = {
            "instId": str(inst_id),
            "instType": "SWAP",
            "limit": PAGE_LIMIT,
        }
        if after is not None and str(after) != "":
            params["after"] = str(after)
        outcome = self._classify_read(
            self._request("GET", _TRIGGER_HISTORY_PATH, params=params)
        )
        if isinstance(outcome, ReadFailed):
            logger.info(
                "deepcoin read path=%s instId=%s outcome=ReadFailed",
                _TRIGGER_HISTORY_PATH,
                inst_id,
            )
            return outcome
        data = outcome.data
        if data is None:
            data = []
        if not isinstance(data, list):
            return ReadFailed("INVALID_DATA")
        rows: list[dict[str, Any]] = []
        for row in data:
            if not isinstance(row, dict):
                return ReadFailed("INVALID_DATA")
            ord_id = str(row.get("ordId") or "")
            if not ord_id:
                return ReadFailed("MISSING_ORD_ID")
            rows.append(row)
        last_ord_id = str(rows[-1].get("ordId") or "") if rows else None
        return HistoryPage(
            rows=rows, full=len(data) >= PAGE_LIMIT, last_ord_id=last_ord_id
        )

    def list_trigger_history(self, inst_id: str) -> ReadOutcome:
        """触发单历史完整分页：after=<上一页最后 ordId> 游标，按 ordId 去重。"""
        all_rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        cursor: str | None = None
        for _ in range(1, MAX_HISTORY_PAGES + 1):
            page = self.trigger_history_page(inst_id, cursor)
            if isinstance(page, ReadFailed):
                return page
            if not page.rows:
                logger.info(
                    "deepcoin read path=%s instId=%s outcome=ReadResult rows=%s",
                    _TRIGGER_HISTORY_PATH,
                    inst_id,
                    len(all_rows),
                )
                return ReadResult(all_rows)
            new_ids: list[str] = []
            page_ids: list[str] = []
            for row in page.rows:
                ord_id = str(row.get("ordId") or "")
                page_ids.append(ord_id)
                if ord_id in seen:
                    continue
                seen.add(ord_id)
                new_ids.append(ord_id)
                all_rows.append(row)
            if not new_ids:
                return ReadFailed("PAGINATION_INCOMPLETE")
            if not page.full:
                logger.info(
                    "deepcoin read path=%s instId=%s outcome=ReadResult rows=%s",
                    _TRIGGER_HISTORY_PATH,
                    inst_id,
                    len(all_rows),
                )
                return ReadResult(all_rows)
            next_cursor = page_ids[-1]
            if next_cursor == cursor:
                return ReadFailed("PAGINATION_INCOMPLETE")
            cursor = next_cursor
        return ReadFailed("PAGINATION_INCOMPLETE")

    def get_instruments(
        self, inst_type: str = "SWAP", inst_id: str | None = None
    ) -> ReadOutcome:
        """公开合约规格接口（不签名）。"""
        params: dict[str, Any] = {"instType": str(inst_type)}
        if inst_id:
            params["instId"] = str(inst_id)
        result = self._classify_read(
            self._request("GET", "/deepcoin/market/instruments", params=params, auth=False)
        )
        logger.info(
            "deepcoin read path=/deepcoin/market/instruments outcome=%s",
            result.__class__.__name__,
        )
        return result


def _result_summary(result: PlaceResult) -> str:
    if isinstance(result, Accepted):
        return f"Accepted venue_order_id={result.venue_order_id}"
    if isinstance(result, Rejected):
        return f"Rejected code={result.code} http={result.http_status}"
    return f"Unknown reason={result.reason}"


def is_loopback_url(url: str) -> bool:
    try:
        host = urlparse(url).hostname
    except ValueError:
        return False
    return (host or "").lower() in ("127.0.0.1", "localhost", "::1")


def validate_client_order_id(value: Any) -> bool:
    return isinstance(value, str) and bool(CLIENT_ORDER_ID_RE.fullmatch(value))
